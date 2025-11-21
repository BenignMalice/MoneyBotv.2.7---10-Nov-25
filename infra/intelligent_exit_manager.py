"""
Intelligent Exit Manager - Advanced Trade Management
Automatically manages breakeven moves, partial profits, and volatility-based adjustments.

Features:
1. Auto-move SL to breakeven when profit targets are hit
2. Take partial profits at specified levels
3. Adjust SL based on VIX/volatility spikes
4. Per-trade customizable rules
5. Telegram notifications for all actions
"""

import logging
import json
import os
import sys
from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
from pathlib import Path
import MetaTrader5 as mt5

logger = logging.getLogger(__name__)

# Import the exit logger
try:
    from infra.intelligent_exit_logger import get_exit_logger
    exit_logger_available = True
except ImportError:
    logger.warning("intelligent_exit_logger not available - database logging disabled")
    exit_logger_available = False


class ExitRule:
    """Represents exit management rules for a single position"""
    
    def __init__(
        self,
        ticket: int,
        symbol: str,
        entry_price: float,
        direction: str,
        initial_sl: float,
        initial_tp: float,
        breakeven_profit_pct: float = 20.0,  # % of potential profit to trigger breakeven (20% = 0.2 R)
        partial_profit_pct: float = 50.0,  # % of potential profit for partial exit (50% = 0.5 R)
        partial_close_pct: float = 50.0,  # % to close at partial level (DISABLED if volume <= 0.01 lots)
        vix_threshold: float = 18.0,  # VIX level to trigger wider stops
        vix_multiplier: float = 1.5,  # SL multiplier when VIX > threshold
        use_hybrid_stops: bool = True,  # Use ATR + VIX hybrid for stop adjustment
        trailing_enabled: bool = True,  # Trailing starts after breakeven
        created_at: Optional[str] = None
    ):
        self.ticket = ticket
        self.symbol = symbol
        self.entry_price = entry_price
        self.direction = direction.lower()
        self.initial_sl = initial_sl
        self.initial_tp = initial_tp
        self.breakeven_profit_pct = breakeven_profit_pct
        self.partial_profit_pct = partial_profit_pct
        self.partial_close_pct = partial_close_pct
        
        # Calculate potential profit (R) for % calculations
        if direction.lower() == "buy":
            self.potential_profit = initial_tp - entry_price
            self.risk = entry_price - initial_sl
        else:  # sell
            self.potential_profit = entry_price - initial_tp
            self.risk = initial_sl - entry_price
        
        self.risk_reward_ratio = self.potential_profit / self.risk if self.risk > 0 else 0
        self.vix_threshold = vix_threshold
        self.vix_multiplier = vix_multiplier
        self.use_hybrid_stops = use_hybrid_stops
        self.trailing_enabled = trailing_enabled
        self.created_at = created_at or datetime.now().isoformat()
        
        # State tracking
        self.breakeven_triggered = False
        self.partial_triggered = False
        self.vix_adjustment_active = False
        self.hybrid_adjustment_active = False
        self.trailing_active = False  # NEW: Trailing starts after breakeven
        self.last_trailing_sl = None  # Track last trailing SL
        # Snapshot of advanced gating signals captured at rule creation (optional)
        self.advanced_gate: Dict[str, Any] = {}
        self.last_check = None
        self.actions_taken = []
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON storage"""
        return {
            "ticket": self.ticket,
            "symbol": self.symbol,
            "entry_price": self.entry_price,
            "direction": self.direction,
            "initial_sl": self.initial_sl,
            "initial_tp": self.initial_tp,
            "breakeven_profit_pct": self.breakeven_profit_pct,
            "partial_profit_pct": self.partial_profit_pct,
            "partial_close_pct": self.partial_close_pct,
            "potential_profit": self.potential_profit,
            "risk": self.risk,
            "risk_reward_ratio": self.risk_reward_ratio,
            "vix_threshold": self.vix_threshold,
            "vix_multiplier": self.vix_multiplier,
            "use_hybrid_stops": self.use_hybrid_stops,
            "trailing_enabled": self.trailing_enabled,
            "created_at": self.created_at,
            "breakeven_triggered": self.breakeven_triggered,
            "partial_triggered": self.partial_triggered,
            "vix_adjustment_active": self.vix_adjustment_active,
            "hybrid_adjustment_active": self.hybrid_adjustment_active,
            "trailing_active": self.trailing_active,
            "last_trailing_sl": self.last_trailing_sl,
            "last_check": self.last_check,
            "actions_taken": self.actions_taken,
            "advanced_gate": self.advanced_gate
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'ExitRule':
        """Create from dictionary"""
        rule = cls(
            ticket=data["ticket"],
            symbol=data["symbol"],
            entry_price=data["entry_price"],
            direction=data["direction"],
            initial_sl=data["initial_sl"],
            initial_tp=data["initial_tp"],
            breakeven_profit_pct=data.get("breakeven_profit_pct", 30.0),
            partial_profit_pct=data.get("partial_profit_pct", 60.0),
            partial_close_pct=data.get("partial_close_pct", 50.0),
            vix_threshold=data.get("vix_threshold", 18.0),
            vix_multiplier=data.get("vix_multiplier", 1.5),
            use_hybrid_stops=data.get("use_hybrid_stops", True),
            trailing_enabled=data.get("trailing_enabled", True),
            created_at=data.get("created_at")
        )
        rule.breakeven_triggered = data.get("breakeven_triggered", False)
        rule.partial_triggered = data.get("partial_triggered", False)
        rule.vix_adjustment_active = data.get("vix_adjustment_active", False)
        rule.hybrid_adjustment_active = data.get("hybrid_adjustment_active", False)
        rule.trailing_active = data.get("trailing_active", False)
        rule.last_trailing_sl = data.get("last_trailing_sl")
        rule.last_check = data.get("last_check")
        rule.actions_taken = data.get("actions_taken", [])
        rule.advanced_gate = data.get("advanced_gate", {})
        return rule


class IntelligentExitManager:
    """
    Manages intelligent exit rules for open positions.
    
    Monitors positions and automatically:
    - Moves SL to breakeven when profit target is hit
    - Takes partial profits at specified levels
    - Adjusts SL when VIX exceeds threshold
    - Advanced-Enhanced: Adapts triggers based on market conditions (stretch, momentum, alignment)
    - Shadow Mode: Run DTMS alongside Intelligent Exits for comparison
    """
    
    def __init__(
        self,
        mt5_service,
        storage_file: str = "data/intelligent_exits.json",
        check_interval: int = 30,  # seconds between checks
        binance_service=None,  # NEW: Binance streaming service
        order_flow_service=None,  # NEW: Order flow service
        shadow_mode_enabled: bool = False,  # NEW: Shadow mode toggle
        shadow_mode_duration_days: int = 14  # NEW: Shadow mode duration
    ):
        self.mt5 = mt5_service
        self.storage_file = Path(storage_file)
        self.check_interval = check_interval
        self.rules: Dict[int, ExitRule] = {}  # ticket -> ExitRule
        
        # NEW: Binance and order flow integration
        self.binance_service = binance_service
        self.order_flow_service = order_flow_service
        
        # NEW: Shadow mode configuration
        self.shadow_mode_enabled = shadow_mode_enabled
        self.shadow_mode_duration_days = shadow_mode_duration_days
        self.shadow_mode_start_date = None
        self.shadow_mode_end_date = None
        
        # NEW: Order flow auto-execution configuration
        self.whale_auto_tighten_sl = True  # Auto-tighten SL on whale alerts
        self.whale_auto_partial_exit = True  # Auto-partial exit on CRITICAL whales
        self.whale_critical_tighten_pct = 0.15  # Tighten SL to within 0.15% of current price for CRITICAL
        self.whale_high_tighten_pct = 0.25  # Tighten SL to within 0.25% for HIGH
        self.whale_critical_partial_pct = 50.0  # Close 50% on CRITICAL whale
        self.whale_high_partial_pct = 25.0  # Close 25% on HIGH whale
        
        self.void_auto_partial_exit = True  # Auto-partial exit before liquidity voids
        self.void_partial_exit_pct = 50.0  # Close 50% before void
        self.void_distance_threshold = 0.08  # Auto-close if within 0.08% (very close)
        self.void_close_all_threshold = 0.05  # Close 100% if within 0.05%
        
        # Shadow mode tracking
        if self.shadow_mode_enabled:
            self.shadow_mode_start_date = datetime.now()
            self.shadow_mode_end_date = self.shadow_mode_start_date + timedelta(days=shadow_mode_duration_days)
            logger.info(f"🔍 Shadow Mode ENABLED - Duration: {shadow_mode_duration_days} days")
            logger.info(f"   Start: {self.shadow_mode_start_date.strftime('%Y-%m-%d %H:%M:%S')}")
            logger.info(f"   End: {self.shadow_mode_end_date.strftime('%Y-%m-%d %H:%M:%S')}")
        else:
            logger.info("📊 Standard Intelligent Exit Mode - Shadow mode disabled")
        
        # Initialize database logger
        self.db_logger = None
        if exit_logger_available:
            try:
                self.db_logger = get_exit_logger()
                logger.info("Database logging enabled for intelligent exits")
            except Exception as e:
                logger.warning(f"Failed to initialize database logger: {e}")
        
        # Ensure data directory exists
        self.storage_file.parent.mkdir(parents=True, exist_ok=True)
        
        # Load existing rules
        self._load_rules()
        
        # Log integration status
        integrations = []
        if binance_service:
            integrations.append("Binance streaming")
        if order_flow_service:
            integrations.append("Order flow")
        
        integration_status = " + ".join(integrations) if integrations else "MT5 only"
        logger.info(f"IntelligentExitManager initialized (storage: {self.storage_file}) - Advanced-Enhanced exits enabled")
        logger.info(f"   Real-time data: {integration_status}")
    
    def add_rule(
        self,
        ticket: int,
        symbol: str,
        entry_price: float,
        direction: str,
        initial_sl: float,
        initial_tp: float,
        breakeven_profit_pct: float = 20.0,
        partial_profit_pct: float = 50.0,
        partial_close_pct: float = 50.0,
        vix_threshold: float = 18.0,
        vix_multiplier: float = 1.5,
        use_hybrid_stops: bool = True,
        trailing_enabled: bool = True,
        is_startup_recovery: bool = False
    ) -> ExitRule:
        """Add exit management rule for a position"""
        rule = ExitRule(
            ticket=ticket,
            symbol=symbol,
            entry_price=entry_price,
            direction=direction,
            initial_sl=initial_sl,
            initial_tp=initial_tp,
            breakeven_profit_pct=breakeven_profit_pct,
            partial_profit_pct=partial_profit_pct,
            partial_close_pct=partial_close_pct,
            vix_threshold=vix_threshold,
            vix_multiplier=vix_multiplier,
            use_hybrid_stops=use_hybrid_stops,
            trailing_enabled=trailing_enabled
        )
        
        self.rules[ticket] = rule

        # Note: Advanced gate capture removed from add_rule() - use add_rule_advanced() instead
        # This prevents NameError when advanced_features is not available
        rule.advanced_gate = {}

        self._save_rules()
        
        # Log rule addition to database
        if self.db_logger:
            try:
                self.db_logger.log_action(
                    ticket=ticket,
                    symbol=symbol,
                    action_type="rule_added",
                    details={
                        "entry_price": entry_price,
                        "direction": direction,
                        "initial_sl": initial_sl,
                        "initial_tp": initial_tp,
                        "breakeven_profit_pct": breakeven_profit_pct,
                        "partial_profit_pct": partial_profit_pct,
                        "partial_close_pct": partial_close_pct,
                        "vix_threshold": vix_threshold,
                        "vix_multiplier": vix_multiplier,
                        "use_hybrid_stops": use_hybrid_stops,
                        "trailing_enabled": trailing_enabled,
                        "potential_profit": rule.potential_profit,
                        "risk": rule.risk,
                        "risk_reward_ratio": rule.risk_reward_ratio
                    },
                    success=True
                )
            except Exception as e:
                logger.warning(f"Failed to log rule addition to database: {e}")
        
        if is_startup_recovery:
            logger.info(f"🔄 Recovered exit rule for ticket {ticket} ({symbol}) - monitoring resumed")
        else:
            logger.info(f"✅ Added exit rule for ticket {ticket} ({symbol})")
            logger.warning(
                f"⚠️ IMPORTANT: Intelligent exit management requires the Telegram bot (chatgpt_bot.py) "
                f"to be running continuously. If the bot is not running, breakeven/partial profit/trailing "
                f"stops will NOT execute automatically! Ensure chatgpt_bot.py is active."
            )
        return rule
    
    def _calculate_advanced_triggers(
        self, 
        advanced_features: Optional[Dict[str, Any]],
        base_breakeven_pct: float = 30.0,
        base_partial_pct: float = 60.0
    ) -> Dict[str, Any]:
        """
        Calculate adaptive trigger levels based on Advanced market conditions.

        Returns dict with:
        - breakeven_pct: Adjusted breakeven trigger percentage
        - partial_pct: Adjusted partial profit trigger percentage
        - reasoning: Human-readable explanation of adjustments
        - advanced_factors: List of Advanced factors that influenced the adjustment
        """
        
        if not advanced_features:
            return {
                "breakeven_pct": base_breakeven_pct,
                "partial_pct": base_partial_pct,
                "reasoning": "No Advanced features available - using standard triggers",
                "advanced_factors": []
            }
        
        # Start with base values
        breakeven_pct = base_breakeven_pct
        partial_pct = base_partial_pct
        adjustments = []
        advanced_factors = []
        
        # Extract Advanced features from nested structure
        # Advanced features come from getMarketData() as v8_insights → timeframes → M5/M15/H1
        # OR from build_features_advanced() as features → M15/M5/H1
        # We'll use M15 as the primary timeframe for exit decisions
        v8_data = None
        
        # Try v8_insights structure (from API)
        if "v8_insights" in advanced_features:
            timeframes = advanced_features["v8_insights"].get("timeframes", {})
            v8_data = timeframes.get("M15") or timeframes.get("M5") or timeframes.get("H1")
        
        # Try features structure (from build_features_advanced)
        if not v8_data and "features" in advanced_features:
            features = advanced_features["features"]
            v8_data = features.get("M15") or features.get("M5") or features.get("H1")
        
        # Try direct access (if Advanced features passed as flat dict)
        if not v8_data:
            v8_data = advanced_features
        
        # 1. RMAG (Price Stretch) - TIGHTEN if stretched
        rmag = v8_data.get("rmag", {})
        ema200_atr = rmag.get("ema200_atr", 0)
        vwap_atr = rmag.get("vwap_atr", 0)
        
        if abs(ema200_atr) > 2.0 or abs(vwap_atr) > 1.8:
            # EXTREME stretch → Take profits EARLY (20%/40%)
            breakeven_pct = 20.0
            partial_pct = 40.0
            stretch_direction = "above" if ema200_atr > 0 else "below"
            adjustments.append(f"RMAG stretched ({ema200_atr:.1f}σ {stretch_direction} EMA200) → TIGHTEN to 20%/40%")
            advanced_factors.append("rmag_stretched")
        
        # 2. EMA Slope - WIDEN for quality trends
        ema_slope = v8_data.get("ema_slope", {})
        ema50_slope = ema_slope.get("ema50", 0)
        ema200_slope = ema_slope.get("ema200", 0)
        
        quality_uptrend = ema50_slope > 0.15 and ema200_slope > 0.05
        quality_downtrend = ema50_slope < -0.15 and ema200_slope < -0.05
        
        if (quality_uptrend or quality_downtrend) and abs(ema200_atr) < 1.5:
            # Quality trend + NOT stretched → Let it RUN (40%/70%)
            if "rmag_stretched" not in advanced_factors:  # Don't override stretch tightening
                breakeven_pct = max(breakeven_pct, 40.0)
                partial_pct = max(partial_pct, 70.0)
                adjustments.append("Quality EMA trend + normal range → WIDEN to 40%/70%")
                advanced_factors.append("quality_trend")
        
        # 3. Volatility State - TIGHTEN for squeezes
        vol_state = v8_data.get("vol_trend", {})
        state = vol_state.get("state", "")
        
        if "squeeze" in state:
            # Squeeze state → Breakout imminent, TIGHTEN (20%/40%)
            if "rmag_stretched" not in advanced_factors:
                breakeven_pct = min(breakeven_pct, 25.0)
                partial_pct = min(partial_pct, 50.0)
                adjustments.append(f"Volatility squeeze ({state}) → TIGHTEN to 25%/50%")
                advanced_factors.append("squeeze")
        
        # 4. Momentum Quality - TIGHTEN for fake momentum
        pressure = v8_data.get("pressure", {})
        is_fake = pressure.get("is_fake", False)
        
        if is_fake:
            # Fake momentum (high RSI + weak ADX) → Fade risk HIGH
            breakeven_pct = min(breakeven_pct, 20.0)
            partial_pct = min(partial_pct, 40.0)
            adjustments.append("Fake momentum (high RSI + weak ADX) → TIGHTEN to 20%/40%")
            advanced_factors.append("fake_momentum")
        
        # 5. MTF Alignment - WIDEN for strong alignment
        mtf_score_data = v8_data.get("mtf_score", {})
        mtf_score = mtf_score_data.get("score", 0)
        
        if mtf_score >= 2 and "quality_trend" in advanced_factors:
            # Strong MTF alignment + quality trend → MAXIMIZE (40%/80%)
            breakeven_pct = max(breakeven_pct, 40.0)
            partial_pct = max(partial_pct, 80.0)
            adjustments.append(f"Strong MTF alignment ({mtf_score}/3) + quality trend → WIDEN to 40%/80%")
            advanced_factors.append("mtf_aligned")
        
        # 6. Liquidity Targets - TIGHTEN if near liquidity zone
        liquidity = v8_data.get("liquidity", {})
        pdl_dist = liquidity.get("pdl_dist_atr", 999)
        pdh_dist = liquidity.get("pdh_dist_atr", 999)
        equal_highs = liquidity.get("equal_highs", False)
        equal_lows = liquidity.get("equal_lows", False)
        
        if pdl_dist < 0.5 or pdh_dist < 0.5 or equal_highs or equal_lows:
            # Near liquidity zone → Stop hunt risk, TIGHTEN
            breakeven_pct = min(breakeven_pct, 25.0)
            partial_pct = min(partial_pct, 50.0)
            adjustments.append("Near liquidity zone (PDH/PDL/equal highs-lows) → TIGHTEN to 25%/50%")
            advanced_factors.append("liquidity_risk")
        
        # 7. VWAP Deviation - TIGHTEN for outer zone
        vwap_dev = v8_data.get("vwap_dev", {})
        zone = vwap_dev.get("zone", "inside")
        
        if zone == "outer":
            # Outer VWAP zone → Mean reversion risk HIGH
            breakeven_pct = min(breakeven_pct, 25.0)
            partial_pct = min(partial_pct, 45.0)
            adjustments.append("Outer VWAP zone → Mean reversion risk, TIGHTEN to 25%/45%")
            advanced_factors.append("vwap_outer")
        
        # Build reasoning
        if not adjustments:
            reasoning = "No Advanced adjustments needed - market conditions normal (using standard 30%/60%)"
        else:
            reasoning = " | ".join(adjustments)
        
        return {
            "breakeven_pct": round(breakeven_pct, 1),
            "partial_pct": round(partial_pct, 1),
            "reasoning": reasoning,
            "advanced_factors": advanced_factors,
            "base_breakeven_pct": base_breakeven_pct,
            "base_partial_pct": base_partial_pct
        }
    
    def add_rule_advanced(
        self,
        ticket: int,
        symbol: str,
        entry_price: float,
        direction: str,
        initial_sl: float,
        initial_tp: float,
        advanced_features: Optional[Dict[str, Any]] = None,
        base_breakeven_pct: float = 20.0,
        base_partial_pct: float = 50.0,
        partial_close_pct: float = 50.0,
        vix_threshold: float = 18.0,
        vix_multiplier: float = 1.5,
        use_hybrid_stops: bool = True,
        trailing_enabled: bool = True,
        is_startup_recovery: bool = False
    ) -> Dict[str, Any]:
        """
        Add Advanced-enhanced exit management rule for a position.
        
        Advanced features automatically adjust breakeven/partial triggers based on:
        - RMAG stretch (tighten if >2σ)
        - EMA slope quality (widen for quality trends)
        - Volatility state (tighten for squeezes)
        - Momentum quality (tighten for fake momentum)
        - MTF alignment (widen for strong confluence)
        - Liquidity proximity (tighten near PDH/PDL)
        - VWAP deviation (tighten in outer zone)
        
        Returns: Dict with rule and Advanced adjustment details
        """

        # Calculate Advanced-adjusted triggers
        advanced_result = self._calculate_advanced_triggers(
            advanced_features=advanced_features,
            base_breakeven_pct=base_breakeven_pct,
            base_partial_pct=base_partial_pct
        )
        
        # Create rule with adjusted triggers
        rule = ExitRule(
            ticket=ticket,
            symbol=symbol,
            entry_price=entry_price,
            direction=direction,
            initial_sl=initial_sl,
            initial_tp=initial_tp,
            breakeven_profit_pct=advanced_result["breakeven_pct"],
            partial_profit_pct=advanced_result["partial_pct"],
            partial_close_pct=partial_close_pct,
            vix_threshold=vix_threshold,
            vix_multiplier=vix_multiplier,
            use_hybrid_stops=use_hybrid_stops,
            trailing_enabled=trailing_enabled
        )
        
        self.rules[ticket] = rule
        self._save_rules()
        
        # Log Advanced-enhanced rule addition to database
        if self.db_logger:
            try:
                self.db_logger.log_action(
                    ticket=ticket,
                    symbol=symbol,
                    action_type="rule_added_v8",
                    details={
                        "entry_price": entry_price,
                        "direction": direction,
                        "initial_sl": initial_sl,
                        "initial_tp": initial_tp,
                        "base_breakeven_pct": base_breakeven_pct,
                        "base_partial_pct": base_partial_pct,
                        "advanced_breakeven_pct": advanced_result["breakeven_pct"],
                        "advanced_partial_pct": advanced_result["partial_pct"],
                        "advanced_reasoning": advanced_result["reasoning"],
                        "advanced_factors": advanced_result["advanced_factors"],
                        "partial_close_pct": partial_close_pct,
                        "vix_threshold": vix_threshold,
                        "use_hybrid_stops": use_hybrid_stops,
                        "trailing_enabled": trailing_enabled,
                        "potential_profit": rule.potential_profit,
                        "risk": rule.risk,
                        "risk_reward_ratio": rule.risk_reward_ratio
                    },
                    success=True
                )
            except Exception as e:
                logger.warning(f"Failed to log Advanced rule addition to database: {e}")
        
        if is_startup_recovery:
            logger.info(f"🔄 Recovered Advanced-enhanced exit rule for ticket {ticket} ({symbol})")
        else:
            logger.info(
                f"✅ Added Advanced-enhanced exit rule for ticket {ticket} ({symbol})\n"
                f"   Base triggers: {base_breakeven_pct}% / {base_partial_pct}%\n"
                f"   Advanced-adjusted: {advanced_result['breakeven_pct']}% / {advanced_result['partial_pct']}%\n"
                f"   Reasoning: {advanced_result['reasoning']}\n"
                f"   Advanced factors: {', '.join(advanced_result['advanced_factors']) if advanced_result['advanced_factors'] else 'None'}"
            )
        
        return {
            "rule": rule,
            "advanced_adjustments": advanced_result,
            "success": True
        }
    
    def _cleanup_stale_rules(self):
        """Remove rules for positions that are no longer open"""
        try:
            # Get all open positions
            if not self.mt5.connect():
                logger.warning("MT5 not connected, skipping stale rule cleanup")
                return
            positions = mt5.positions_get()
            open_tickets = {pos.ticket for pos in positions} if positions else set()
            
            # Find stale rules
            stale_tickets = [ticket for ticket in self.rules.keys() if ticket not in open_tickets]
            
            if stale_tickets:
                logger.info(f"🧹 Removing {len(stale_tickets)} stale exit rule(s) (positions closed)")
                for ticket in stale_tickets:
                    rule = self.rules[ticket]
                    logger.info(f"   → Removing rule for ticket {ticket} ({rule.symbol}) - position closed")
                    
                    # Log removal to database
                    if self.db_logger:
                        try:
                            self.db_logger.log_action(
                                ticket=ticket,
                                symbol=rule.symbol,
                                action_type="rule_removed_stale",
                                details={
                                    "reason": "position_closed",
                                    "created_at": rule.created_at,
                                    "actions_taken": rule.actions_taken
                                }
                            )
                        except Exception as e:
                            logger.debug(f"Failed to log stale rule removal: {e}")
                    
                    # Remove from memory
                    del self.rules[ticket]
                
                # Save updated rules
                self._save_rules()
                logger.info(f"✅ Cleanup complete - {len(self.rules)} active rule(s) remaining")
            else:
                logger.debug("No stale rules found - all rules match open positions")
                
        except Exception as e:
            logger.error(f"Error during stale rule cleanup: {e}", exc_info=True)
    
    def remove_rule(self, ticket: int) -> bool:
        """Remove exit rule (called when position closes)"""
        if ticket in self.rules:
            rule = self.rules[ticket]
            
            # Log rule removal to database
            if self.db_logger:
                try:
                    self.db_logger.log_action(
                        ticket=ticket,
                        symbol=rule.symbol,
                        action_type="rule_removed",
                        details={
                            "actions_taken": rule.actions_taken,
                            "breakeven_triggered": rule.breakeven_triggered,
                            "partial_triggered": rule.partial_triggered,
                            "hybrid_adjustment_active": rule.hybrid_adjustment_active,
                            "trailing_active": rule.trailing_active,
                            "duration": (datetime.now() - datetime.fromisoformat(rule.created_at)).total_seconds() if rule.created_at else None
                        },
                        success=True
                    )
                except Exception as e:
                    logger.warning(f"Failed to log rule removal to database: {e}")
            
            del self.rules[ticket]
            self._save_rules()
            logger.info(f"Removed exit rule for ticket {ticket}")
            return True
        return False
    
    def get_rule(self, ticket: int) -> Optional[ExitRule]:
        """Get exit rule for a ticket"""
        return self.rules.get(ticket)
    
    def get_all_rules(self) -> List[ExitRule]:
        """Get all active exit rules"""
        return list(self.rules.values())
    
    def check_exits(self, vix_price: Optional[float] = None) -> List[Dict[str, Any]]:
        """
        Check all positions with exit rules and execute actions as needed.
        
        Args:
            vix_price: Current VIX price (if None, will fetch from Yahoo Finance)
        
        Returns:
            List of actions taken
        """
        actions = []
        
        if not self.rules:
            return actions
        
        # Connect to MT5
        if not self.mt5.connect():
            logger.warning("MT5 not connected, skipping exit check")
            return actions
        
        # Get VIX if not provided
        if vix_price is None:
            vix_price = self._get_vix_price()
        
        # Get all open positions
        positions = mt5.positions_get()
        if positions is None:
            # MT5 error - do NOT clean up rules
            logger.error(f"MT5 positions_get() returned None - skipping check. Error: {mt5.last_error()}")
            return actions
        elif len(positions) == 0:
            # Truly no positions - clean up ALL rules
            logger.info(f"No open positions found, cleaning up {len(self.rules)} rule(s)")
            closed_tickets = list(self.rules.keys())
            for ticket in closed_tickets:
                self.remove_rule(ticket)
            return actions
        
        position_tickets = {pos.ticket for pos in positions}
        
        # Check each rule
        for ticket, rule in list(self.rules.items()):
            # If position is closed, remove rule
            if ticket not in position_tickets:
                # Log enhanced closure information and get closure details
                closure_info = self._log_position_closure(ticket, rule)
                if closure_info:
                    # Add closure as an action for Telegram notification
                    actions.append({
                        "type": "position_closed",
                        "ticket": ticket,
                        **closure_info
                    })
                self.remove_rule(ticket)
                continue
            
            # Get position and verify it still exists (race condition protection)
            position = next((p for p in positions if p.ticket == ticket), None)
            if not position:
                # Position was closed between the check and now - skip it
                logger.debug(f"Position {ticket} no longer found, skipping (likely closed)")
                continue
            
            # Double-check position still exists in MT5 (prevents using stale position data)
            current_position = mt5.positions_get(ticket=ticket)
            if not current_position or len(current_position) == 0:
                logger.debug(f"Position {ticket} verified as closed, removing rule")
                closure_info = self._log_position_closure(ticket, rule)
                if closure_info:
                    actions.append({
                        "type": "position_closed",
                        "ticket": ticket,
                        **closure_info
                    })
                self.remove_rule(ticket)
                continue
            
            # Use the current position data (not stale)
            position = current_position[0]
            
            # 🔴 CRITICAL: Skip range scalping trades (handled by RangeScalpingExitManager)
            # Check if this ticket is managed by RangeScalpingExitManager
            try:
                # Try to get RangeScalpingExitManager from registry or check position comment
                is_range_scalp = False
                
                # Check position comment for range scalp identifier
                if position.comment:
                    comment_lower = position.comment.lower()
                    if "range_scalp" in comment_lower or "range scalping" in comment_lower:
                        is_range_scalp = True
                
                # Also check if ticket is in RangeScalpingExitManager's active trades
                # (if available via registry or global reference)
                if not is_range_scalp:
                    try:
                        # Attempt to check RangeScalpingExitManager (may not be initialized)
                        from desktop_agent import registry
                        if hasattr(registry, 'range_scalp_exit_manager') and registry.range_scalp_exit_manager:
                            active_range_tickets = registry.range_scalp_exit_manager.get_active_ticket_list()
                            if ticket in active_range_tickets:
                                is_range_scalp = True
                    except (ImportError, AttributeError, Exception):
                        # RangeScalpingExitManager not available or ticket not found - continue normally
                        pass
                
                if is_range_scalp:
                    logger.debug(f"Skipping intelligent exit check for range scalping trade {ticket}")
                    continue  # Skip this position - RangeScalpingExitManager handles it
            except Exception as e:
                logger.debug(f"Error checking if trade {ticket} is range scalp: {e}")
                # Continue with normal processing if check fails
            
            try:
                # Refresh Advanced gates from provider (if available)
                try:
                    self._update_advanced_gate(rule)
                except Exception:
                    pass
                # Check and execute exit actions
                rule_actions = self._check_position_exits(rule, position, vix_price)
                actions.extend(rule_actions)
                
                # Update last check time
                rule.last_check = datetime.now().isoformat()
                
            except Exception as e:
                logger.error(f"Error checking exits for ticket {ticket}: {e}", exc_info=True)
        
        # Save updated rules
        if actions:
            self._save_rules()
        
        return actions

    def _update_advanced_gate(self, rule: ExitRule) -> None:
        """Refresh rule.advanced_gate from an optional advanced provider.
        
        Provider may expose:
          - get_advanced_features(symbol) -> { features: { M5|M15|H1: {...}, mtf_score, vp } }
          - or get_multi(symbol) -> { M5|M15|H1: {...} }
        """
        ap = getattr(self, "advanced_provider", None)
        if not ap:
            return
        features = None
        try:
            if hasattr(ap, "get_advanced_features"):
                out = ap.get_advanced_features(rule.symbol)
                if isinstance(out, dict):
                    features = out.get("features")
            if features is None and hasattr(ap, "get_multi"):
                multi = ap.get_multi(rule.symbol)
                if isinstance(multi, dict):
                    features = {"M5": multi.get("M5", {}), "M15": multi.get("M15", {}), "H1": multi.get("H1", {})}
        except Exception:
            return
        if not features or not isinstance(features, dict):
            return
        v8 = features.get("M15") or features.get("M5") or features.get("H1") or {}
        rmag = (v8.get("rmag") or {})
        ema_slope = (v8.get("ema_slope") or {})
        vol_trend = (v8.get("vol_trend") or {})
        vwap_dev = (v8.get("vwap") or v8.get("vwap_dev") or {})
        mtf = features.get("mtf_score", {}) or v8.get("mtf_score", {})
        vp = features.get("vp", {}) or v8.get("vp", {})
        gate = {
            "ema50_slope": float(ema_slope.get("ema50", 0) or 0),
            "ema200_slope": float(ema_slope.get("ema200", 0) or 0),
            "vol_state": str(vol_trend.get("state", "")),
            "ema200_atr": float(rmag.get("ema200_atr", 0) or 0),
            "vwap_zone": str(vwap_dev.get("zone", "inside")),
            "mtf_total": int(mtf.get("total", mtf.get("score", 0)) or 0),
            "mtf_max": int(mtf.get("max", 3) or 3),
            "hvn_dist_atr": float(vp.get("hvn_dist_atr", 999) or 999),
        }
        rule.advanced_gate = gate
        try:
            logger.debug(
                f"Gates refresh for {rule.symbol} ticket {rule.ticket}: "
                f"vol={gate['vol_state']} mtf={gate['mtf_total']}/{gate['mtf_max']} "
                f"rmag={gate['ema200_atr']:.2f} vwap={gate['vwap_zone']} hvn={gate['hvn_dist_atr']:.2f}"
            )
        except Exception:
            pass
    
    def _log_position_closure(self, ticket: int, rule: ExitRule) -> Optional[Dict[str, Any]]:
        """
        Log detailed information about a closed position.
        Determines if closure was manual or automatic, and records final state.
        """
        try:
            # Get historical trade data from MT5 to determine actual exit reason
            import MetaTrader5 as mt5
            from datetime import datetime as dt, timedelta
            
            # Get deal history for this ticket (last 30 days)
            deals = mt5.history_deals_get(
                dt.now() - timedelta(days=30),
                dt.now(),
                position=ticket
            )
            
            closure_reason = "Unknown"
            final_pl = 0.0
            exit_price = 0.0
            
            if deals and len(deals) > 0:
                # Last deal for this position is the exit
                exit_deal = deals[-1]
                final_pl = exit_deal.profit
                exit_price = exit_deal.price
                
                # Determine closure reason from deal comment or type
                if exit_deal.comment:
                    comment_lower = exit_deal.comment.lower()
                    if "sl" in comment_lower or "stop loss" in comment_lower:
                        closure_reason = "Stop Loss Hit"
                    elif "tp" in comment_lower or "take profit" in comment_lower:
                        closure_reason = "Take Profit Hit"
                    elif "close" in comment_lower or "manual" in comment_lower:
                        closure_reason = "Manual Closure"
                    elif "breakeven" in comment_lower:
                        closure_reason = "Intelligent Exit - Breakeven"
                    elif "partial" in comment_lower:
                        closure_reason = "Intelligent Exit - Partial Profit"
                    else:
                        closure_reason = "Manual Closure"  # Default if no specific marker
                else:
                    closure_reason = "Manual Closure"  # No comment usually means manual
            
            # Calculate if any intelligent exit actions were taken
            actions_summary = []
            if rule.breakeven_triggered:
                actions_summary.append("Breakeven SL moved")
            if rule.partial_triggered:
                actions_summary.append("Partial profit taken")
            if rule.hybrid_adjustment_active:
                actions_summary.append("Hybrid ATR+VIX adjustment applied")
            if rule.trailing_active:
                actions_summary.append("ATR trailing active")
            
            actions_executed = ", ".join(actions_summary) if actions_summary else "None"
            
            # Determine if this was a manual closure without intelligent exits
            is_manual_without_protection = (
                closure_reason == "Manual Closure" and 
                rule.last_check is not None and  # Was monitored
                not any([rule.breakeven_triggered, rule.partial_triggered, rule.hybrid_adjustment_active])
            )
            
            # Determine if position closed before monitoring could start
            closed_unmonitored = rule.last_check is None
            
            # Log to database
            if self.db_logger:
                self.db_logger.log_action(
                    ticket=ticket,
                    symbol=rule.symbol,
                    action_type="position_closed",
                    old_sl=rule.initial_sl,
                    new_sl=exit_price,
                    volume=0.0,  # Not applicable for closure
                    profit=final_pl,
                    atr=None,
                    vix=None,
                    success=True,
                    details={
                        "closure_reason": closure_reason,
                        "entry_price": rule.entry_price,
                        "exit_price": exit_price,
                        "direction": rule.direction,
                        "final_pl": final_pl,
                        "intelligent_actions_taken": actions_executed,
                        "breakeven_triggered": rule.breakeven_triggered,
                        "partial_triggered": rule.partial_triggered,
                        "trailing_active": rule.trailing_active,
                        "was_monitored": rule.last_check is not None,
                        "manual_closure": closure_reason == "Manual Closure",
                        "closed_unmonitored": closed_unmonitored
                    }
                )
            
            # Enhanced logging based on closure type
            if closed_unmonitored:
                logger.error(
                    f"⚠️ CRITICAL: Position {ticket} ({rule.symbol}) closed BEFORE intelligent exits could monitor it! "
                    f"Reason: {closure_reason} | Entry: {rule.entry_price} | Exit: {exit_price} | P/L: ${final_pl:.2f} | "
                    f"Possible cause: Bot was offline/restarting when position closed or never checked after creation."
                )
            elif is_manual_without_protection:
                logger.warning(
                    f"🟡 MANUAL CLOSURE: Position {ticket} ({rule.symbol}) closed manually before intelligent exits could execute. "
                    f"Entry: {rule.entry_price} | Exit: {exit_price} | P/L: ${final_pl:.2f} | "
                    f"Actions taken: {actions_executed} | "
                    f"The position was being monitored but no protection actions had triggered yet."
                )
            elif closure_reason in ["Stop Loss Hit", "Take Profit Hit"]:
                logger.info(
                    f"✅ Position {ticket} ({rule.symbol}) closed via {closure_reason}. "
                    f"Entry: {rule.entry_price} | Exit: {exit_price} | P/L: ${final_pl:.2f} | "
                    f"Intelligent actions executed: {actions_executed}"
                )
            else:
                logger.info(
                    f"📊 Position {ticket} ({rule.symbol}) closed. Reason: {closure_reason} | "
                    f"Entry: {rule.entry_price} | Exit: {exit_price} | P/L: ${final_pl:.2f} | "
                    f"Actions: {actions_executed}"
                )
            
            # Return closure info for Telegram notification (will be used by background task)
            return {
                "ticket": ticket,
                "symbol": rule.symbol,
                "closure_reason": closure_reason,
                "manual_closure": closure_reason == "Manual Closure",
                "closed_unmonitored": closed_unmonitored,
                "actions_executed": actions_executed,
                "final_pl": final_pl,
                "exit_price": exit_price,
                "entry_price": rule.entry_price,
                "direction": rule.direction
            }
            
        except Exception as e:
            logger.error(f"Error logging closure for ticket {ticket}: {e}", exc_info=True)
            return None
    
    def _check_position_exits(
        self,
        rule: ExitRule,
        position,
        vix_price: Optional[float]
    ) -> List[Dict[str, Any]]:
        """Check a single position for exit actions"""
        actions = []
        
        current_price = position.price_current
        current_sl = position.sl if position.sl else rule.initial_sl
        current_volume = position.volume
        
        # Calculate current profit as % of potential profit (R)
        # This works for any trade size!
        if rule.direction == "buy":
            price_movement = current_price - rule.entry_price
        else:
            price_movement = rule.entry_price - current_price
        
        # Calculate what % of potential profit we've achieved
        # Handle edge case where potential_profit is 0 (invalid TP or SL)
        if rule.potential_profit <= 0:
            logger.warning(f"Invalid potential_profit ({rule.potential_profit}) for ticket {rule.ticket} - skipping profit-based triggers")
            profit_pct = 0
        else:
            profit_pct = (price_movement / rule.potential_profit * 100)
        
        # Also calculate R (risk units) for logging
        # R = profit / risk (e.g., 0.3R = 30% of potential profit for 1:1 R:R trade)
        r_achieved = (price_movement / rule.risk) if rule.risk > 0 else 0
        
        # 0.5. Optional: Use M1 latest candle for early detection (enhanced precision)
        # This provides faster detection than position.price_current alone
        try:
            from infra.streamer_data_access import get_latest_candle
            m1_candle = get_latest_candle(rule.symbol, "M1", max_age_seconds=120)  # Max 2 min old
            
            if m1_candle:
                # Use M1 close price for more precise detection (faster than position price updates)
                m1_price = m1_candle['close']
                if rule.direction == "buy":
                    m1_price_movement = m1_price - rule.entry_price
                else:
                    m1_price_movement = rule.entry_price - m1_price
                
                # Calculate profit % using M1 price (more recent)
                if rule.potential_profit > 0:
                    m1_profit_pct = (m1_price_movement / rule.potential_profit * 100)
                    # Use the higher of the two (M1 or position price) for trigger detection
                    if m1_profit_pct > profit_pct:
                        profit_pct = m1_profit_pct
                        current_price = m1_price  # Update current_price for action execution
                        logger.debug(f"Using M1 price {m1_price} for {rule.symbol} (more recent than position price)")
        except Exception as e:
            # Fallback: continue with position price if M1 unavailable
            logger.debug(f"M1 price check failed for {rule.symbol}: {e}, using position price")
        
        # 1. Check breakeven trigger (% of potential profit)
        if not rule.breakeven_triggered and profit_pct >= rule.breakeven_profit_pct:
            action = self._move_to_breakeven(rule, position, current_price)
            if action:
                actions.append(action)
                rule.breakeven_triggered = True
                # Enable trailing after breakeven if enabled
                if rule.trailing_enabled:
                    rule.trailing_active = True
                    rule.last_trailing_sl = action.get("new_sl")
                    logger.info(f"✅ Trailing stops ACTIVATED for ticket {rule.ticket}")
                rule.actions_taken.append({
                    "action": "breakeven",
                    "timestamp": datetime.now().isoformat(),
                    "profit_pct": profit_pct,
                    "r_achieved": r_achieved
                })
        
        # 2. Check partial profit trigger (SKIP if volume <= 0.01 - prevent premature closure of small positions!)
        if not rule.partial_triggered and profit_pct >= rule.partial_profit_pct:
            if current_volume > 0.01:  # Only take partial profits on trades > 0.01 lots (prevent premature closure)
                action = self._take_partial_profit(rule, position, current_price, profit_pct, r_achieved)
                if action:
                    actions.append(action)
                    rule.partial_triggered = True
                    rule.actions_taken.append({
                        "action": "partial_profit",
                        "timestamp": datetime.now().isoformat(),
                        "profit_pct": profit_pct,
                        "r_achieved": r_achieved,
                        "closed_pct": rule.partial_close_pct
                    })
            else:
                logger.info(f"Skipping partial profit for ticket {rule.ticket}: volume {current_volume} too small (<= 0.01 lots) - preventing premature closure | At {profit_pct:.1f}% of TP ({r_achieved:.2f}R)")
                rule.partial_triggered = True  # Mark as triggered so we don't keep checking

        # After partial, if breakeven already set, we may allow trailing if gates pass
        if rule.breakeven_triggered and (not rule.trailing_active) and rule.trailing_enabled:
            try:
                if self._trailing_gates_pass(rule, profit_pct, r_achieved):
                    rule.trailing_active = True
                    logger.info(f"�o. Trailing stops ACTIVATED (post-partial) for ticket {rule.ticket}")
            except Exception:
                pass

        # 3. ONE-TIME Hybrid ATR + VIX initial adjustment (for pre-breakeven widening)
        if rule.use_hybrid_stops and not rule.breakeven_triggered:
            # Only apply initial hybrid adjustment BEFORE breakeven
            if not rule.hybrid_adjustment_active:
                action = self._adjust_hybrid_atr_vix(rule, position, current_price, vix_price)
                if action:
                    actions.append(action)
                    rule.hybrid_adjustment_active = True
                    rule.actions_taken.append({
                        "action": "hybrid_adjustment",
                        "timestamp": datetime.now().isoformat(),
                        "vix_price": vix_price,
                        "details": action.get("details", {})
                    })
        
        # 4. CONTINUOUS ATR-based trailing (after breakeven)
        # If gates don't pass yet, keep trailing disabled
        if rule.trailing_active and rule.breakeven_triggered:
            try:
                if not self._trailing_gates_pass(rule, profit_pct, r_achieved):
                    logger.info(f"⏳ Trailing gated for ticket {rule.ticket} — holding off trailing updates")
                    rule.trailing_active = False
            except Exception:
                pass
        if rule.trailing_active and rule.breakeven_triggered:
            action = self._trail_stop_atr(rule, position, current_price)
            if action:
                actions.append(action)
                rule.last_trailing_sl = action.get("new_sl")
                rule.actions_taken.append({
                    "action": "trailing_stop",
                    "timestamp": datetime.now().isoformat(),
                    "new_sl": action.get("new_sl"),
                    "atr": action.get("details", {}).get("atr")
                })
        
        # 5. NEW: Binance momentum reversal check
        if self.binance_service and self.binance_service.running:
            binance_actions = self._check_binance_momentum(rule, position, current_price)
            actions.extend(binance_actions)
        
        # 6. NEW: Whale order protection
        if self.order_flow_service and self.order_flow_service.running:
            whale_actions = self._check_whale_orders(rule, position)
            actions.extend(whale_actions)
        
        # 7. NEW: Liquidity void warnings
        if self.order_flow_service and self.order_flow_service.running:
            void_actions = self._check_liquidity_voids(rule, position, current_price)
            actions.extend(void_actions)
        
        return actions

    def _trailing_gates_pass(self, rule: ExitRule, profit_pct: float, r_achieved: float) -> bool:
        """Return True if trailing should be enabled based on Advanced/structure guards.

        Gates (any missing data falls back to safe defaults):
        - Partial already taken OR r_achieved >= 0.6
        - vol_state not a squeeze
        - mtf_total >= 2 (timeframe alignment)
        - abs(ema200_atr) <= 2.0 (not stretched) and vwap_zone != 'outer'
        - hvn_dist_atr >= 0.3 (avoid HVN magnet proximity)
        """
        g = getattr(rule, "advanced_gate", {}) or {}

        # Profit/partial gate
        partial_or_r = bool(rule.partial_triggered) or (r_achieved >= 0.6)

        vol_ok = str(g.get("vol_state", "")).find("squeeze") == -1
        mtf_ok = int(g.get("mtf_total", 0)) >= 2
        rmag_ok = abs(float(g.get("ema200_atr", 0))) <= 2.0
        vwap_ok = str(g.get("vwap_zone", "inside")) != "outer"
        hvn_ok = float(g.get("hvn_dist_atr", 999)) >= 0.3

        decision = all([partial_or_r, vol_ok, mtf_ok, rmag_ok, vwap_ok, hvn_ok])
        try:
            logger.debug(
                f"Trail gates for {rule.symbol} ticket {rule.ticket}: "
                f"partial_or_r={partial_or_r} vol_ok={vol_ok} mtf_ok={mtf_ok} "
                f"rmag_ok={rmag_ok} vwap_ok={vwap_ok} hvn_ok={hvn_ok} -> {decision}"
            )
        except Exception:
            pass
        return decision
    
    def _move_to_breakeven(self, rule: ExitRule, position, current_price: float) -> Optional[Dict[str, Any]]:
        """Move stop loss to breakeven (entry price)"""
        try:
            # Calculate breakeven SL (entry + small buffer for spread)
            symbol_info = mt5.symbol_info(rule.symbol)
            if not symbol_info:
                logger.error(f"Could not get symbol info for {rule.symbol}")
                return None
            
            spread = symbol_info.spread * symbol_info.point
            
            if rule.direction == "buy":
                new_sl = rule.entry_price + spread  # Slightly above entry
            else:
                new_sl = rule.entry_price - spread  # Slightly below entry
            
            # Don't move SL backwards
            current_sl = position.sl if position.sl else rule.initial_sl
            if rule.direction == "buy" and new_sl <= current_sl:
                logger.debug(f"Breakeven SL {new_sl} not better than current {current_sl}, skipping")
                return None
            if rule.direction == "sell" and new_sl >= current_sl:
                logger.debug(f"Breakeven SL {new_sl} not better than current {current_sl}, skipping")
                return None
            
            # Modify position
            success = self._modify_position_sl(rule.ticket, new_sl, position.tp)
            
            if success:
                logger.info(f"✅ Moved SL to breakeven for {rule.symbol} (ticket {rule.ticket}): {current_sl:.5f} → {new_sl:.5f}")
                
                # Log to database
                if self.db_logger:
                    try:
                        # Calculate profit percentage achieved
                        price_movement = abs(current_price - rule.entry_price)
                        potential_profit = abs(rule.initial_tp - rule.entry_price)
                        profit_pct = (price_movement / potential_profit * 100) if potential_profit > 0 else 0
                        
                        self.db_logger.log_action(
                            ticket=rule.ticket,
                            symbol=rule.symbol,
                            action_type="breakeven",
                            old_sl=current_sl,
                            new_sl=new_sl,
                            profit_pct=profit_pct,
                            r_achieved=profit_pct / 100.0,  # R-multiple approximation
                            details={
                                "entry_price": rule.entry_price,
                                "current_price": current_price,
                                "direction": rule.direction
                            },
                            success=True
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log breakeven to database: {e}")
                
                return {
                    "action": "breakeven",
                    "ticket": rule.ticket,
                    "symbol": rule.symbol,
                    "old_sl": current_sl,
                    "new_sl": new_sl,
                    "timestamp": datetime.now().isoformat()
                }
            else:
                logger.error(f"Failed to move SL to breakeven for ticket {rule.ticket}")
                
                # Log failure to database
                if self.db_logger:
                    try:
                        self.db_logger.log_action(
                            ticket=rule.ticket,
                            symbol=rule.symbol,
                            action_type="breakeven",
                            old_sl=current_sl,
                            new_sl=new_sl,
                            success=False,
                            error_message="Failed to modify position in MT5"
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log breakeven failure to database: {e}")
                
                return None
                
        except Exception as e:
            logger.error(f"Error moving to breakeven for ticket {rule.ticket}: {e}", exc_info=True)
            return None
    
    def _take_partial_profit(
        self,
        rule: ExitRule,
        position,
        current_price: float,
        profit_pct: float,
        r_achieved: float
    ) -> Optional[Dict[str, Any]]:
        """Take partial profit by closing a percentage of the position"""
        try:
            current_volume = position.volume
            close_volume = current_volume * (rule.partial_close_pct / 100.0)
            
            # Round to broker's volume step (usually 0.01)
            close_volume = round(close_volume, 2)
            
            if close_volume <= 0:
                logger.warning(f"Partial close volume too small for ticket {rule.ticket}")
                return None
            
            # Ensure we don't close more than available
            if close_volume > current_volume:
                close_volume = current_volume
            
            # Prepare close request
            symbol = rule.symbol
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": close_volume,
                "type": mt5.ORDER_TYPE_SELL if rule.direction == "buy" else mt5.ORDER_TYPE_BUY,
                "position": rule.ticket,
                "price": current_price,
                "deviation": 20,
                "magic": 0,
                "comment": f"Partial profit ({rule.partial_close_pct}%)",
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            
            result = mt5.order_send(request)
            
            if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                logger.info(f"✅ Partial profit taken for {symbol} (ticket {rule.ticket}): Closed {close_volume} lots at {profit_pct:.1f}% of TP ({r_achieved:.2f}R)")
                
                # Update rule's expected volume (position was partially closed)
                # Note: This will be updated on next check_exits() call from actual position volume
                # But we mark partial_triggered here to prevent duplicate actions
                
                # Calculate profit realized
                # Get symbol info for profit calculation
                symbol_info = mt5.symbol_info(symbol)
                contract_size = symbol_info.trade_contract_size if symbol_info else 100000
                
                # Correct profit calculation:
                # profit = price_movement × volume × contract_size
                # For BTCUSD: $840 move × 0.05 lots × 1 contract = $42.00
                # For Gold: $13 move × 0.05 lots × 100 oz = $65.00
                # For Forex: 0.01 move × 0.05 lots × 100,000 units = $50.00
                price_movement = abs(current_price - rule.entry_price)
                profit_realized = price_movement * close_volume * contract_size
                
                # Log to database
                if self.db_logger:
                    try:
                        self.db_logger.log_action(
                            ticket=rule.ticket,
                            symbol=symbol,
                            action_type="partial_profit",
                            volume_closed=close_volume,
                            volume_remaining=current_volume - close_volume,
                            profit_realized=profit_realized,
                            profit_pct=profit_pct,
                            r_achieved=r_achieved,
                            details={
                                "entry_price": rule.entry_price,
                                "exit_price": current_price,
                                "direction": rule.direction,
                                "close_percent": rule.partial_close_pct
                            },
                            success=True
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log partial profit to database: {e}")
                
                return {
                    "action": "partial_profit",
                    "ticket": rule.ticket,
                    "symbol": symbol,
                    "closed_volume": close_volume,
                    "remaining_volume": current_volume - close_volume,
                    "profit_pct": profit_pct,
                    "r_achieved": r_achieved,
                    "timestamp": datetime.now().isoformat()
                }
            else:
                error_code = result.retcode if result else "unknown"
                logger.error(f"Failed to take partial profit for ticket {rule.ticket}: {error_code}")
                
                # Log failure to database
                if self.db_logger:
                    try:
                        self.db_logger.log_action(
                            ticket=rule.ticket,
                            symbol=symbol,
                            action_type="partial_profit",
                            volume_closed=close_volume,
                            success=False,
                            error_message=f"MT5 error: {error_code}"
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log partial profit failure to database: {e}")
                
                return None
                
        except Exception as e:
            logger.error(f"Error taking partial profit for ticket {rule.ticket}: {e}", exc_info=True)
            return None
    
    def _take_partial_profit_by_pct(
        self,
        rule: ExitRule,
        position,
        current_price: float,
        close_percent: float,
        reason: str = "Manual partial exit"
    ) -> Optional[Dict[str, Any]]:
        """
        Take partial profit by closing a specific percentage of position.
        
        Args:
            rule: ExitRule for this position
            position: MT5 position object
            current_price: Current market price
            close_percent: Percentage to close (e.g., 50.0 = close 50%)
            reason: Reason for partial exit (for logging)
        """
        try:
            current_volume = position.volume
            close_volume = current_volume * (close_percent / 100.0)
            
            # Round to broker's volume step (usually 0.01)
            close_volume = round(close_volume, 2)
            
            if close_volume <= 0:
                logger.warning(f"Partial close volume too small for ticket {rule.ticket}")
                return None
            
            # Ensure we don't close more than available
            if close_volume > current_volume:
                close_volume = current_volume
            
            # Prepare close request
            symbol = rule.symbol
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": close_volume,
                "type": mt5.ORDER_TYPE_SELL if rule.direction == "buy" else mt5.ORDER_TYPE_BUY,
                "position": rule.ticket,
                "price": current_price,
                "deviation": 20,
                "magic": 0,
                "comment": reason,
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            
            result = mt5.order_send(request)
            
            if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                logger.info(f"✅ Partial exit taken for {symbol} (ticket {rule.ticket}): Closed {close_volume} lots ({close_percent}%) - {reason}")
                
                # Calculate profit realized
                symbol_info = mt5.symbol_info(symbol)
                contract_size = symbol_info.trade_contract_size if symbol_info else 100000
                price_movement = abs(current_price - rule.entry_price)
                profit_realized = price_movement * close_volume * contract_size
                
                # Log to database
                if self.db_logger:
                    try:
                        self.db_logger.log_action(
                            ticket=rule.ticket,
                            symbol=symbol,
                            action_type="partial_profit",
                            volume_closed=close_volume,
                            volume_remaining=current_volume - close_volume,
                            profit_realized=profit_realized,
                            details={"reason": reason, "close_percent": close_percent},
                            success=True
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log partial exit to database: {e}")
                
                return {
                    "action": "partial_profit",
                    "type": "void_partial_exit",
                    "ticket": rule.ticket,
                    "symbol": symbol,
                    "closed_volume": close_volume,
                    "remaining_volume": current_volume - close_volume,
                    "close_percent": close_percent,
                    "reason": reason,
                    "timestamp": datetime.now().isoformat()
                }
            else:
                error_code = result.retcode if result else "unknown"
                logger.error(f"Failed to take partial exit for ticket {rule.ticket}: {error_code}")
                return None
                
        except Exception as e:
            logger.error(f"Error taking partial exit for ticket {rule.ticket}: {e}", exc_info=True)
            return None
    
    def _close_position_fully(
        self,
        rule: ExitRule,
        position,
        current_price: float,
        reason: str = "Manual closure"
    ) -> Optional[Dict[str, Any]]:
        """
        Close entire position.
        
        Args:
            rule: ExitRule for this position
            position: MT5 position object
            current_price: Current market price
            reason: Reason for closure (for logging)
        """
        try:
            close_volume = position.volume
            
            if close_volume <= 0:
                return None
            
            # Prepare close request
            symbol = rule.symbol
            request = {
                "action": mt5.TRADE_ACTION_DEAL,
                "symbol": symbol,
                "volume": close_volume,
                "type": mt5.ORDER_TYPE_SELL if rule.direction == "buy" else mt5.ORDER_TYPE_BUY,
                "position": rule.ticket,
                "price": current_price,
                "deviation": 20,
                "magic": 0,
                "comment": reason,
                "type_time": mt5.ORDER_TIME_GTC,
                "type_filling": mt5.ORDER_FILLING_IOC,
            }
            
            result = mt5.order_send(request)
            
            if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                logger.info(f"✅ Position closed for {symbol} (ticket {rule.ticket}): {reason}")
                
                # Log to database
                if self.db_logger:
                    try:
                        self.db_logger.log_action(
                            ticket=rule.ticket,
                            symbol=symbol,
                            action_type="position_closed",
                            volume_closed=close_volume,
                            details={"reason": reason},
                            success=True
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log closure to database: {e}")
                
                return {
                    "action": "position_closed",
                    "type": "void_full_close",
                    "ticket": rule.ticket,
                    "symbol": symbol,
                    "reason": reason,
                    "timestamp": datetime.now().isoformat()
                }
            else:
                error_code = result.retcode if result else "unknown"
                logger.error(f"Failed to close position {rule.ticket}: {error_code}")
                return None
                
        except Exception as e:
            logger.error(f"Error closing position {rule.ticket}: {e}", exc_info=True)
            return None
    
    def _adjust_hybrid_atr_vix(
        self,
        rule: ExitRule,
        position,
        current_price: float,
        vix_price: Optional[float]
    ) -> Optional[Dict[str, Any]]:
        """
        Hybrid ATR + VIX stop adjustment with multi-timeframe analysis.
        
        Logic:
        - M1 ATR: Micro-volatility (intraday spikes, fast adaptation)
        - M30 ATR: Trend volatility (smoother, less noise)
        - VIX: Market fear/volatility (macro context)
        - Combine all three for intelligent stop adjustment
        
        Formula:
        - Calculate M1 and M30 ATR for the symbol
        - Use weighted average: (M1 * 0.3) + (M30 * 0.7) for stability
        - If VIX > threshold: Use ATR * (1 + (VIX - threshold) / 10)
        - If VIX normal: Use ATR * 1.0 (no adjustment)
        - New SL = Entry - (ATR_adjusted * multiplier)
        
        Example:
        - M1 ATR = 8.0, M30 ATR = 5.0, VIX = 20, threshold = 18
        - Combined ATR = (8.0 * 0.3) + (5.0 * 0.7) = 5.9
        - ATR_adjusted = 5.9 * (1 + (20 - 18) / 10) = 5.9 * 1.2 = 7.08
        - More volatile markets get wider stops automatically
        """
        try:
            current_sl = position.sl if position.sl else rule.initial_sl
            
            # Try to get ATR from streamer (M1 + M30), fallback to direct MT5
            try:
                from infra.streamer_data_access import calculate_atr
                
                # Get M1 ATR for micro-volatility
                m1_atr = calculate_atr(rule.symbol, "M1", period=14)
                
                # Get M30 ATR for trend volatility
                m30_atr = calculate_atr(rule.symbol, "M30", period=14)
                
                # Use weighted average: M1 (30%) + M30 (70%) for stability
                if m1_atr and m30_atr:
                    atr = (m1_atr * 0.3) + (m30_atr * 0.7)
                    logger.debug(f"Hybrid ATR for {rule.symbol}: M1={m1_atr:.2f}, M30={m30_atr:.2f}, Combined={atr:.2f}")
                elif m30_atr:
                    # Fallback: use only M30 if M1 not available
                    atr = m30_atr
                    logger.debug(f"Using M30 ATR only for {rule.symbol}: {atr:.2f}")
                elif m1_atr:
                    # Fallback: use only M1 if M30 not available
                    atr = m1_atr
                    logger.debug(f"Using M1 ATR only for {rule.symbol}: {atr:.2f}")
                else:
                    atr = None
                    
            except Exception as e:
                logger.debug(f"Streamer ATR calculation failed, using direct MT5: {e}")
                atr = None
            
            # Fallback to direct MT5 if streamer failed
            if atr is None or atr == 0:
                import MetaTrader5 as mt5
                # Ensure MT5 is initialized
                if not mt5.initialize():
                    logger.warning(f"MT5 initialization failed, cannot calculate ATR for {rule.symbol}")
                    return None
                
                bars = mt5.copy_rates_from_pos(rule.symbol, mt5.TIMEFRAME_M30, 0, 50)
                
                if bars is None or len(bars) < 14:
                    logger.warning(f"Could not get bars for ATR calculation for {rule.symbol}")
                    return None
                
                # Calculate ATR manually
                import numpy as np
                high_low = bars['high'][1:] - bars['low'][1:]
                high_close = np.abs(bars['high'][1:] - bars['close'][:-1])
                low_close = np.abs(bars['low'][1:] - bars['close'][:-1])
                tr = np.maximum(high_low, np.maximum(high_close, low_close))
                atr = np.mean(tr[-14:]) if len(tr) >= 14 else 0
            
            if atr == 0:
                logger.warning(f"ATR is 0 for {rule.symbol}, skipping hybrid adjustment")
                return None
            
            # Calculate VIX-based ATR multiplier
            vix_multiplier = 1.0  # Default (no adjustment)
            if vix_price and vix_price > rule.vix_threshold:
                # For every 1 point VIX above threshold, increase ATR by 10%
                vix_excess = vix_price - rule.vix_threshold
                vix_multiplier = 1.0 + (vix_excess / 10.0)
                # Cap at 2.0x
                vix_multiplier = min(vix_multiplier, 2.0)
            
            # Calculate adjusted ATR
            atr_adjusted = atr * vix_multiplier
            
            # Calculate new SL based on adjusted ATR
            # Use 1.5x ATR as the stop distance (professional standard)
            stop_distance = atr_adjusted * 1.5
            
            if rule.direction == "buy":
                new_sl = current_price - stop_distance
            else:
                new_sl = current_price + stop_distance
            
            # Don't move SL backwards (only widen or keep same)
            if rule.direction == "buy" and new_sl >= current_sl:
                logger.debug(f"Hybrid adjustment would move SL backwards (buy), skipping")
                return None
            if rule.direction == "sell" and new_sl <= current_sl:
                logger.debug(f"Hybrid adjustment would move SL backwards (sell), skipping")
                return None
            
            # Only adjust if the change is significant (> 0.1% of price)
            sl_change = abs(new_sl - current_sl)
            price_threshold = current_price * 0.001  # 0.1% of current price
            if sl_change < price_threshold:
                logger.debug(f"Hybrid adjustment too small ({sl_change:.5f}), skipping")
                return None
            
            # Modify position
            success = self._modify_position_sl(rule.ticket, new_sl, position.tp)
            
            if success:
                logger.info(
                    f"✅ Hybrid ATR+VIX adjustment for {rule.symbol} (ticket {rule.ticket}): "
                    f"{current_sl:.5f} → {new_sl:.5f} | "
                    f"ATR={atr:.3f}, VIX={vix_price if vix_price else 'N/A'}, "
                    f"Multiplier={vix_multiplier:.2f}, Distance={stop_distance:.3f}"
                )
                
                # Log to database
                if self.db_logger:
                    try:
                        self.db_logger.log_action(
                            ticket=rule.ticket,
                            symbol=rule.symbol,
                            action_type="hybrid_adjustment",
                            old_sl=current_sl,
                            new_sl=new_sl,
                            atr_value=atr,
                            vix_value=vix_price,
                            details={
                                "vix_multiplier": vix_multiplier,
                                "atr_adjusted": atr_adjusted,
                                "stop_distance": stop_distance,
                                "current_price": current_price,
                                "direction": rule.direction,
                                "vix_threshold": rule.vix_threshold
                            },
                            success=True
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log hybrid adjustment to database: {e}")
                
                return {
                    "action": "hybrid_adjustment",
                    "ticket": rule.ticket,
                    "symbol": rule.symbol,
                    "old_sl": current_sl,
                    "new_sl": new_sl,
                    "vix_price": vix_price,
                    "timestamp": datetime.now().isoformat(),
                    "details": {
                        "atr": atr,
                        "vix_multiplier": vix_multiplier,
                        "atr_adjusted": atr_adjusted,
                        "stop_distance": stop_distance
                    }
                }
            else:
                logger.error(f"Failed to apply hybrid adjustment for ticket {rule.ticket}")
                
                # Log failure to database
                if self.db_logger:
                    try:
                        self.db_logger.log_action(
                            ticket=rule.ticket,
                            symbol=rule.symbol,
                            action_type="hybrid_adjustment",
                            old_sl=current_sl,
                            new_sl=new_sl,
                            atr_value=atr,
                            vix_value=vix_price,
                            success=False,
                            error_message="Failed to modify position in MT5"
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log hybrid adjustment failure to database: {e}")
                
                return None
                
        except Exception as e:
            logger.error(f"Error applying hybrid adjustment for ticket {rule.ticket}: {e}", exc_info=True)
            return None
    
    def _trail_stop_atr(
        self,
        rule: ExitRule,
        position,
        current_price: float
    ) -> Optional[Dict[str, Any]]:
        """
        CONTINUOUS ATR-based trailing stop (runs every check cycle after breakeven).
        
        Logic:
        - Calculate current ATR from M30 bars
        - New SL = Current Price - (1.5 × ATR) for BUY
        - New SL = Current Price + (1.5 × ATR) for SELL
        - Only moves SL in favorable direction (never backwards)
        - Trails price as it moves in your favor
        
        Example (BUY trade):
        - Price at 3950, ATR = 5.0
        - SL = 3950 - (1.5 × 5.0) = 3942.50
        - Price moves to 3955
        - SL = 3955 - 7.5 = 3947.50 (trailed up!)
        - Price moves to 3960
        - SL = 3960 - 7.5 = 3952.50 (trailed up again!)
        """
        try:
            current_sl = position.sl if position.sl else rule.initial_sl
            
            # Get current ATR
            import MetaTrader5 as mt5
            # Ensure MT5 is initialized
            if not mt5.initialize():
                logger.warning(f"MT5 initialization failed, cannot calculate trailing ATR for {rule.symbol}")
                return None
            
            bars = mt5.copy_rates_from_pos(rule.symbol, mt5.TIMEFRAME_M30, 0, 50)
            
            if bars is None or len(bars) < 14:
                logger.debug(f"Could not get bars for trailing ATR calculation for {rule.symbol}")
                return None
            
            # Calculate ATR
            import numpy as np
            high_low = bars['high'][1:] - bars['low'][1:]
            high_close = np.abs(bars['high'][1:] - bars['close'][:-1])
            low_close = np.abs(bars['low'][1:] - bars['close'][:-1])
            tr = np.maximum(high_low, np.maximum(high_close, low_close))
            atr = np.mean(tr[-14:]) if len(tr) >= 14 else 0
            
            if atr == 0:
                logger.debug(f"ATR is 0 for {rule.symbol}, skipping trail")
                return None
            
            # Calculate new trailing SL based on current price and ATR
            # Use 1.5x ATR as trailing distance (professional standard)
            trailing_distance = atr * 1.5
            
            if rule.direction == "buy":
                new_sl = current_price - trailing_distance
            else:
                new_sl = current_price + trailing_distance
            
            # CRITICAL: Only move SL in favorable direction (NEVER backwards)
            if rule.direction == "buy":
                if new_sl <= current_sl:
                    # New SL would be lower than current - don't trail backwards!
                    return None
            else:  # sell
                if new_sl >= current_sl:
                    # New SL would be higher than current - don't trail backwards!
                    return None
            
            # Check if movement is significant (> 0.05% of price to avoid tiny adjustments)
            sl_change = abs(new_sl - current_sl)
            price_threshold = current_price * 0.0005  # 0.05%
            if sl_change < price_threshold:
                return None
            
            # Modify position
            success = self._modify_position_sl(rule.ticket, new_sl, position.tp)
            
            if success:
                logger.info(
                    f"📈 ATR Trailing Stop for {rule.symbol} (ticket {rule.ticket}): "
                    f"{current_sl:.5f} → {new_sl:.5f} | "
                    f"ATR={atr:.3f}, Distance={trailing_distance:.3f}"
                )
                
                # Log to database
                if self.db_logger:
                    try:
                        self.db_logger.log_action(
                            ticket=rule.ticket,
                            symbol=rule.symbol,
                            action_type="trailing_stop",
                            old_sl=current_sl,
                            new_sl=new_sl,
                            atr_value=atr,
                            details={
                                "trailing_distance": trailing_distance,
                                "current_price": current_price,
                                "direction": rule.direction,
                                "atr_multiplier": 1.5
                            },
                            success=True
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log trailing stop to database: {e}")
                
                return {
                    "action": "trailing_stop",
                    "ticket": rule.ticket,
                    "symbol": rule.symbol,
                    "old_sl": current_sl,
                    "new_sl": new_sl,
                    "timestamp": datetime.now().isoformat(),
                    "details": {
                        "atr": atr,
                        "trailing_distance": trailing_distance,
                        "price": current_price
                    }
                }
            else:
                logger.debug(f"Failed to update trailing SL for ticket {rule.ticket}")
                
                # Log failure to database
                if self.db_logger:
                    try:
                        self.db_logger.log_action(
                            ticket=rule.ticket,
                            symbol=rule.symbol,
                            action_type="trailing_stop",
                            old_sl=current_sl,
                            new_sl=new_sl,
                            atr_value=atr,
                            success=False,
                            error_message="Failed to modify position in MT5"
                        )
                    except Exception as e:
                        logger.warning(f"Failed to log trailing stop failure to database: {e}")
                
                return None
                
        except Exception as e:
            logger.error(f"Error trailing stop for ticket {rule.ticket}: {e}", exc_info=True)
            return None
    
    def _adjust_for_vix(
        self,
        rule: ExitRule,
        position,
        current_price: float,
        vix_price: float
    ) -> Optional[Dict[str, Any]]:
        """Widen stop loss when VIX exceeds threshold (LEGACY - use hybrid instead)"""
        try:
            current_sl = position.sl if position.sl else rule.initial_sl
            
            # Calculate distance from entry to current SL
            sl_distance = abs(current_sl - rule.entry_price)
            
            # Widen by multiplier
            new_distance = sl_distance * rule.vix_multiplier
            
            if rule.direction == "buy":
                new_sl = rule.entry_price - new_distance
            else:
                new_sl = rule.entry_price + new_distance
            
            # Don't move SL backwards (only widen)
            if rule.direction == "buy" and new_sl >= current_sl:
                logger.debug(f"VIX adjustment would move SL backwards (buy), skipping")
                return None
            if rule.direction == "sell" and new_sl <= current_sl:
                logger.debug(f"VIX adjustment would move SL backwards (sell), skipping")
                return None
            
            # Modify position
            success = self._modify_position_sl(rule.ticket, new_sl, position.tp)
            
            if success:
                logger.info(f"✅ Widened SL for VIX spike on {rule.symbol} (ticket {rule.ticket}): {current_sl:.5f} → {new_sl:.5f} (VIX={vix_price:.2f})")
                return {
                    "action": "vix_adjustment",
                    "ticket": rule.ticket,
                    "symbol": rule.symbol,
                    "old_sl": current_sl,
                    "new_sl": new_sl,
                    "vix_price": vix_price,
                    "timestamp": datetime.now().isoformat()
                }
            else:
                logger.error(f"Failed to adjust SL for VIX for ticket {rule.ticket}")
                return None
                
        except Exception as e:
            logger.error(f"Error adjusting for VIX for ticket {rule.ticket}: {e}", exc_info=True)
            return None
    
    def _modify_position_sl(self, ticket: int, new_sl: float, current_tp: float) -> bool:
        """Modify position SL in MT5"""
        try:
            # Ensure MT5 is connected before attempting modification
            if not self.mt5.connect():
                logger.error(f"MT5 not connected, cannot modify position {ticket}")
                return False
            
            if hasattr(self.mt5, 'modify_position'):
                return self.mt5.modify_position(
                    ticket=ticket,
                    new_sl=new_sl,
                    new_tp=current_tp
                )
            else:
                # Fallback: direct MT5 modification
                # Verify MT5 is initialized before calling positions_get
                if not mt5.initialize():
                    logger.error(f"MT5 not initialized, cannot modify position {ticket}")
                    return False
                
                # Get position and verify it still exists (race condition protection)
                position = mt5.positions_get(ticket=ticket)
                if not position or len(position) == 0:
                    logger.warning(f"Position {ticket} no longer exists, cannot modify")
                    return False
                
                position = position[0]
                
                # Verify position still exists one more time before sending order (double-check for race condition)
                verify_pos = mt5.positions_get(ticket=ticket)
                if not verify_pos or len(verify_pos) == 0:
                    logger.warning(f"Position {ticket} was closed during modification attempt")
                    return False
                
                request = {
                    "action": mt5.TRADE_ACTION_SLTP,
                    "symbol": position.symbol,
                    "position": ticket,
                    "sl": new_sl,
                    "tp": current_tp if current_tp else position.tp
                }
                
                result = mt5.order_send(request)
                if result and result.retcode == mt5.TRADE_RETCODE_DONE:
                    return True
                elif result:
                    logger.warning(f"MT5 modify failed for {ticket}: {result.retcode} - {result.comment}")
                    return False
                else:
                    logger.error(f"MT5 modify returned None for {ticket}")
                    return False
                
        except Exception as e:
            logger.error(f"Error modifying position SL for ticket {ticket}: {e}")
            return False
    
    def _get_vix_price(self) -> Optional[float]:
        """Fetch current VIX price from Yahoo Finance"""
        try:
            from infra.market_indices_service import create_market_indices_service
            indices = create_market_indices_service()
            vix_data = indices.get_vix()
            return vix_data.get('price')
        except Exception as e:
            logger.warning(f"Could not fetch VIX price: {e}")
            return None
    
    def _load_rules(self):
        """Load rules from JSON file and cleanup stale rules"""
        if not self.storage_file.exists():
            logger.info("No existing exit rules file found, starting fresh")
            return
        
        try:
            with open(self.storage_file, 'r') as f:
                data = json.load(f)
            
            # Load rules into memory
            for ticket_str, rule_data in data.items():
                ticket = int(ticket_str)
                rule = ExitRule.from_dict(rule_data)
                self.rules[ticket] = rule
            
            if self.rules:
                logger.info(f"✅ Loaded {len(self.rules)} exit rules from storage")
                
                # Auto-cleanup stale rules (positions no longer open)
                self._cleanup_stale_rules()
                
                # Log remaining valid rules
                if self.rules:
                    logger.info(f"📊 Monitoring {len(self.rules)} active position(s) with intelligent exits")
                    for ticket, rule in self.rules.items():
                        logger.info(
                            f"   → Ticket {ticket} ({rule.symbol}): "
                            f"Breakeven={'✅' if rule.breakeven_triggered else '⏳'}, "
                            f"Partial={'✅' if rule.partial_triggered else '⏳'}, "
                            f"LastCheck={rule.last_check or 'Never'}"
                        )
                else:
                    logger.info("🧹 All loaded rules were stale - starting fresh")
            else:
                logger.info("No exit rules to resume - starting fresh")
            
        except Exception as e:
            logger.error(f"Error loading exit rules: {e}", exc_info=True)
    
    def _save_rules(self):
        """Save rules to JSON file (thread-safe with atomic write)"""
        try:
            data = {str(ticket): rule.to_dict() for ticket, rule in self.rules.items()}
            
            # Use atomic write: write to temp file, then rename (prevents corruption)
            temp_file = self.storage_file.with_suffix('.tmp')
            
            # Write to temp file first
            with open(temp_file, 'w') as f:
                json.dump(data, f, indent=2)
                f.flush()
                try:
                    os.fsync(f.fileno())  # Force write to disk
                except AttributeError:
                    pass  # Windows may not have fsync
            
            # Atomic rename (atomic on most filesystems, prevents corruption on crashes)
            try:
                temp_file.replace(self.storage_file)
            except OSError:
                # Fallback: copy on Windows if replace fails
                import shutil
                shutil.move(str(temp_file), str(self.storage_file))
            
            logger.debug(f"Saved {len(self.rules)} exit rules to storage")
            
        except Exception as e:
            logger.error(f"Error saving exit rules: {e}", exc_info=True)
            # Try to clean up temp file if it exists
            try:
                temp_file = self.storage_file.with_suffix('.tmp')
                if temp_file.exists():
                    temp_file.unlink()
            except Exception:
                pass
    
    def _check_binance_momentum(self, rule: ExitRule, position, current_price: float) -> List[Dict[str, Any]]:
        """
        Check Binance real-time momentum for reversal signals.
        
        Early exit if momentum reverses sharply against position.
        """
        actions = []
        
        try:
            # Get recent price history (last 10 ticks = ~10 seconds)
            history = self.binance_service.get_history(rule.symbol, count=10)
            if len(history) < 10:
                return actions
            
            # Calculate momentum
            prices = [t['price'] for t in history]
            momentum = self._calculate_momentum(prices)
            
            # Check for momentum reversal
            if rule.direction == "buy":
                # BUY position but momentum turning sharply negative
                if momentum < -0.20:  # -0.20% sharp reversal
                    logger.warning(f"🔴 Momentum reversal detected for {rule.symbol} (ticket {rule.ticket}): {momentum:.2f}%")
                    actions.append({
                        "type": "momentum_warning",
                        "ticket": rule.ticket,
                        "symbol": rule.symbol,
                        "reason": f"Binance momentum reversal ({momentum:.2f}%)",
                        "momentum": momentum,
                        "recommendation": "Consider tightening stop or partial exit"
                    })
            
            elif rule.direction == "sell":
                # SELL position but momentum turning sharply positive
                if momentum > +0.20:  # +0.20% sharp reversal
                    logger.warning(f"🟢 Momentum reversal detected for {rule.symbol} (ticket {rule.ticket}): {momentum:+.2f}%")
                    actions.append({
                        "type": "momentum_warning",
                        "ticket": rule.ticket,
                        "symbol": rule.symbol,
                        "reason": f"Binance momentum reversal ({momentum:+.2f}%)",
                        "momentum": momentum,
                        "recommendation": "Consider tightening stop or partial exit"
                    })
            
        except Exception as e:
            logger.debug(f"Binance momentum check failed for {rule.symbol}: {e}")
        
        return actions
    
    def _calculate_momentum(self, prices: list) -> float:
        """Calculate momentum as % change with linear regression"""
        if len(prices) < 2:
            return 0.0
        
        # Simple momentum: % change from first to last
        first_price = prices[0]
        last_price = prices[-1]
        
        momentum_pct = ((last_price - first_price) / first_price) * 100
        return momentum_pct
    
    def _convert_to_binance_symbol(self, mt5_symbol: str) -> str:
        """
        Convert MT5 symbol (e.g., "BTCUSDc") to Binance symbol format (e.g., "BTCUSDT").
        
        OrderFlowService stores symbols in UPPERCASE format from stream callbacks.
        """
        symbol = mt5_symbol.upper()
        
        # Remove 'c' suffix
        if symbol.endswith("C"):
            symbol = symbol[:-1]
        
        # Add USDT for crypto pairs
        if symbol.startswith(("BTC", "ETH", "LTC", "XRP", "ADA")):
            if not symbol.endswith("USDT"):
                symbol = symbol.replace("USD", "USDT")
        
        return symbol  # Return UPPERCASE (matching OrderFlowService internal format)
    
    def _check_whale_orders(self, rule: ExitRule, position) -> List[Dict[str, Any]]:
        """
        Check for large whale orders that might impact position.
        
        Automatically tightens SL and/or takes partial exit if enabled.
        """
        actions = []
        
        try:
            # Convert MT5 symbol to Binance format for order flow service
            binance_symbol = self._convert_to_binance_symbol(rule.symbol)
            
            # Get recent whale orders (last 60 seconds)
            recent_whales = self.order_flow_service.get_recent_whales(
                binance_symbol,
                min_size="large"  # $500k+ orders
            )
            
            for whale in recent_whales:
                # Check if whale order is against our position
                if rule.direction == "buy" and whale["side"] == "SELL":
                    # Large SELL whale while we're BUY
                    if whale["usd_value"] >= 500000:  # $500k+
                        severity = "CRITICAL" if whale["usd_value"] >= 1000000 else "HIGH"
                        logger.warning(
                            f"🐋 {severity}: Large SELL whale detected for {rule.symbol} "
                            f"(ticket {rule.ticket}): ${whale['usd_value']:,.0f} @ {whale['price']}"
                        )
                        
                        # Get current price for auto-execution
                        current_price = position.price_current
                        current_sl = position.sl
                        
                        executed_actions = []
                        
                        # ⭐ AUTO-EXECUTE: Tighten Stop Loss
                        if self.whale_auto_tighten_sl:
                            tighten_pct = self.whale_critical_tighten_pct if severity == "CRITICAL" else self.whale_high_tighten_pct
                            # Calculate new SL: within X% of current price (tight protection)
                            if rule.direction == "buy":
                                # For BUY: SL below current price
                                new_sl = current_price * (1 - tighten_pct / 100)
                            else:
                                # For SELL: SL above current price
                                new_sl = current_price * (1 + tighten_pct / 100)
                            
                            # Only tighten if new SL is better than current (closer to price)
                            if rule.direction == "buy" and (current_sl == 0 or new_sl > current_sl):
                                if self._modify_position_sl(rule.ticket, new_sl, position.tp):
                                    logger.info(f"✅ Auto-tightened SL to {new_sl:.5f} due to {severity} whale")
                                    executed_actions.append("sl_tightened")
                                    actions.append({
                                        "type": "whale_sl_tightened",
                                        "ticket": rule.ticket,
                                        "symbol": rule.symbol,
                                        "old_sl": current_sl,
                                        "new_sl": new_sl,
                                        "severity": severity,
                                        "reason": f"Auto-tightened due to ${whale['usd_value']:,.0f} SELL whale"
                                    })
                            elif rule.direction == "sell" and (current_sl == 0 or new_sl < current_sl):
                                if self._modify_position_sl(rule.ticket, new_sl, position.tp):
                                    logger.info(f"✅ Auto-tightened SL to {new_sl:.5f} due to {severity} whale")
                                    executed_actions.append("sl_tightened")
                                    actions.append({
                                        "type": "whale_sl_tightened",
                                        "ticket": rule.ticket,
                                        "symbol": rule.symbol,
                                        "old_sl": current_sl,
                                        "new_sl": new_sl,
                                        "severity": severity,
                                        "reason": f"Auto-tightened due to ${whale['usd_value']:,.0f} BUY whale"
                                    })
                        
                        # ⭐ AUTO-EXECUTE: Partial Exit
                        if self.whale_auto_partial_exit and position.volume > 0.01:
                            partial_pct = self.whale_critical_partial_pct if severity == "CRITICAL" else self.whale_high_partial_pct
                            
                            # Check if we haven't already taken partial for this whale alert (prevent duplicates)
                            whale_action_key = f"whale_partial_{severity}_{whale['usd_value']:.0f}"
                            if whale_action_key not in rule.actions_taken:
                                partial_result = self._take_partial_profit_by_pct(
                                    rule, position, current_price, partial_pct,
                                    reason=f"{severity} whale protection"
                                )
                                if partial_result:
                                    rule.actions_taken.append(whale_action_key)
                                    executed_actions.append("partial_exit")
                                    actions.append(partial_result)
                        
                        # Always send alert notification (even if auto-executed)
                        actions.append({
                            "type": "whale_alert",
                            "ticket": rule.ticket,
                            "symbol": rule.symbol,
                            "reason": f"${whale['usd_value']:,.0f} SELL whale @ {whale['price']}",
                            "whale_size": whale["whale_size"],
                            "whale_side": "SELL",
                            "severity": severity,
                            "executed_actions": executed_actions,
                            "recommendation": "SL tightened & partial exit taken" if executed_actions else "Monitor closely"
                        })
                
                elif rule.direction == "sell" and whale["side"] == "BUY":
                    # Large BUY whale while we're SELL
                    if whale["usd_value"] >= 500000:
                        severity = "CRITICAL" if whale["usd_value"] >= 1000000 else "HIGH"
                        logger.warning(
                            f"🐋 {severity}: Large BUY whale detected for {rule.symbol} "
                            f"(ticket {rule.ticket}): ${whale['usd_value']:,.0f} @ {whale['price']}"
                        )
                        
                        # Get current price for auto-execution
                        current_price = position.price_current
                        current_sl = position.sl
                        
                        executed_actions = []
                        
                        # ⭐ AUTO-EXECUTE: Tighten Stop Loss
                        if self.whale_auto_tighten_sl:
                            tighten_pct = self.whale_critical_tighten_pct if severity == "CRITICAL" else self.whale_high_tighten_pct
                            # Calculate new SL: within X% of current price
                            new_sl = current_price * (1 + tighten_pct / 100)  # SELL: SL above price
                            
                            # Only tighten if new SL is better than current
                            if current_sl == 0 or new_sl < current_sl:
                                if self._modify_position_sl(rule.ticket, new_sl, position.tp):
                                    logger.info(f"✅ Auto-tightened SL to {new_sl:.5f} due to {severity} whale")
                                    executed_actions.append("sl_tightened")
                                    actions.append({
                                        "type": "whale_sl_tightened",
                                        "ticket": rule.ticket,
                                        "symbol": rule.symbol,
                                        "old_sl": current_sl,
                                        "new_sl": new_sl,
                                        "severity": severity,
                                        "reason": f"Auto-tightened due to ${whale['usd_value']:,.0f} BUY whale"
                                    })
                        
                        # ⭐ AUTO-EXECUTE: Partial Exit
                        if self.whale_auto_partial_exit and position.volume > 0.01:
                            partial_pct = self.whale_critical_partial_pct if severity == "CRITICAL" else self.whale_high_partial_pct
                            
                            whale_action_key = f"whale_partial_{severity}_{whale['usd_value']:.0f}"
                            if whale_action_key not in rule.actions_taken:
                                partial_result = self._take_partial_profit_by_pct(
                                    rule, position, current_price, partial_pct,
                                    reason=f"{severity} whale protection"
                                )
                                if partial_result:
                                    rule.actions_taken.append(whale_action_key)
                                    executed_actions.append("partial_exit")
                                    actions.append(partial_result)
                        
                        # Always send alert notification
                        actions.append({
                            "type": "whale_alert",
                            "ticket": rule.ticket,
                            "symbol": rule.symbol,
                            "reason": f"${whale['usd_value']:,.0f} BUY whale @ {whale['price']}",
                            "whale_size": whale["whale_size"],
                            "whale_side": "BUY",
                            "severity": severity,
                            "executed_actions": executed_actions,
                            "recommendation": "SL tightened & partial exit taken" if executed_actions else "Monitor closely"
                        })
            
        except Exception as e:
            logger.debug(f"Whale order check failed for {rule.symbol}: {e}")
        
        return actions
    
    def _check_liquidity_voids(self, rule: ExitRule, position, current_price: float) -> List[Dict[str, Any]]:
        """
        Check if price is approaching liquidity voids.
        
        Automatically executes partial or full exit if enabled.
        """
        actions = []
        
        try:
            # Convert MT5 symbol to Binance format for order flow service
            binance_symbol = self._convert_to_binance_symbol(rule.symbol)
            
            # Get liquidity voids
            voids = self.order_flow_service.get_liquidity_voids(binance_symbol)
            
            for void in voids:
                # Calculate distance to void
                if rule.direction == "buy":
                    # Check for ASK voids above current price (where we'd exit)
                    if void["side"] == "ask" and current_price < void["price_from"]:
                        distance = void["price_from"] - current_price
                        distance_pct = (distance / current_price) * 100
                        
                        # Alert if within 0.1% of void
                        if distance_pct < 0.1:
                            logger.warning(
                                f"⚠️ Liquidity void ahead for {rule.symbol} (ticket {rule.ticket}): "
                                f"{void['price_from']:.2f} → {void['price_to']:.2f} (severity: {void['severity']:.1f}x, distance: {distance_pct:.3f}%)"
                            )
                            
                            executed_actions = []
                            
                            # ⭐ AUTO-EXECUTE: Close 100% if very close to void
                            if distance_pct <= self.void_close_all_threshold and position.volume > 0.01:
                                # Close entire position to avoid slippage
                                close_result = self._close_position_fully(
                                    rule, position, current_price,
                                    reason=f"Very close to liquidity void ({distance_pct:.3f}%)"
                                )
                                if close_result:
                                    executed_actions.append("full_close")
                                    actions.append(close_result)
                            
                            # ⭐ AUTO-EXECUTE: Partial exit before void
                            elif distance_pct <= self.void_distance_threshold and self.void_auto_partial_exit and position.volume > 0.01:
                                void_action_key = f"void_partial_{void['price_from']:.2f}"
                                if void_action_key not in rule.actions_taken:
                                    partial_result = self._take_partial_profit_by_pct(
                                        rule, position, current_price, self.void_partial_exit_pct,
                                        reason=f"Liquidity void protection ({distance_pct:.3f}% away)"
                                    )
                                    if partial_result:
                                        rule.actions_taken.append(void_action_key)
                                        executed_actions.append("partial_exit")
                                        actions.append(partial_result)
                            
                            # Always send warning notification
                            actions.append({
                                "type": "void_warning",
                                "ticket": rule.ticket,
                                "symbol": rule.symbol,
                                "reason": f"Approaching liquidity void at {void['price_from']:.2f}",
                                "void_side": "ask",
                                "void_range": f"{void['price_from']:.2f} → {void['price_to']:.2f}",
                                "severity": void["severity"],
                                "distance_pct": distance_pct,
                                "executed_actions": executed_actions,
                                "recommendation": "Position closed" if "full_close" in executed_actions else \
                                                 "Partial exit taken" if "partial_exit" in executed_actions else \
                                                 "Consider partial exit before void"
                            })
                
                elif rule.direction == "sell":
                    # Check for BID voids below current price (where we'd exit)
                    if void["side"] == "bid" and current_price > void["price_to"]:
                        distance = current_price - void["price_to"]
                        distance_pct = (distance / current_price) * 100
                        
                        # Alert if within 0.1% of void
                        if distance_pct < 0.1:
                            logger.warning(
                                f"⚠️ Liquidity void ahead for {rule.symbol} (ticket {rule.ticket}): "
                                f"{void['price_from']:.2f} → {void['price_to']:.2f} (severity: {void['severity']:.1f}x, distance: {distance_pct:.3f}%)"
                            )
                            
                            executed_actions = []
                            
                            # ⭐ AUTO-EXECUTE: Close 100% if very close to void
                            if distance_pct <= self.void_close_all_threshold and position.volume > 0.01:
                                close_result = self._close_position_fully(
                                    rule, position, current_price,
                                    reason=f"Very close to liquidity void ({distance_pct:.3f}%)"
                                )
                                if close_result:
                                    executed_actions.append("full_close")
                                    actions.append(close_result)
                            
                            # ⭐ AUTO-EXECUTE: Partial exit before void
                            elif distance_pct <= self.void_distance_threshold and self.void_auto_partial_exit and position.volume > 0.01:
                                void_action_key = f"void_partial_{void['price_to']:.2f}"
                                if void_action_key not in rule.actions_taken:
                                    partial_result = self._take_partial_profit_by_pct(
                                        rule, position, current_price, self.void_partial_exit_pct,
                                        reason=f"Liquidity void protection ({distance_pct:.3f}% away)"
                                    )
                                    if partial_result:
                                        rule.actions_taken.append(void_action_key)
                                        executed_actions.append("partial_exit")
                                        actions.append(partial_result)
                            
                            # Always send warning notification
                            actions.append({
                                "type": "void_warning",
                                "ticket": rule.ticket,
                                "symbol": rule.symbol,
                                "reason": f"Approaching liquidity void at {void['price_to']:.2f}",
                                "void_side": "bid",
                                "void_range": f"{void['price_from']:.2f} → {void['price_to']:.2f}",
                                "severity": void["severity"],
                                "distance_pct": distance_pct,
                                "executed_actions": executed_actions,
                                "recommendation": "Position closed" if "full_close" in executed_actions else \
                                                 "Partial exit taken" if "partial_exit" in executed_actions else \
                                                 "Consider partial exit before void"
                            })
            
        except Exception as e:
            logger.debug(f"Liquidity void check failed for {rule.symbol}: {e}")
        
        return actions
    
    def is_shadow_mode_active(self) -> bool:
        """Check if shadow mode is currently active"""
        if not self.shadow_mode_enabled:
            return False
        
        if self.shadow_mode_end_date is None:
            return False
        
        return datetime.now() < self.shadow_mode_end_date
    
    def get_shadow_mode_status(self) -> Dict[str, Any]:
        """Get current shadow mode status and statistics"""
        if not self.shadow_mode_enabled:
            return {
                "enabled": False,
                "message": "Shadow mode is disabled"
            }
        
        if not self.is_shadow_mode_active():
            return {
                "enabled": True,
                "active": False,
                "message": f"Shadow mode period ended on {self.shadow_mode_end_date.strftime('%Y-%m-%d %H:%M:%S')}"
            }
        
        remaining_days = (self.shadow_mode_end_date - datetime.now()).days
        return {
            "enabled": True,
            "active": True,
            "start_date": self.shadow_mode_start_date.isoformat() if self.shadow_mode_start_date else None,
            "end_date": self.shadow_mode_end_date.isoformat() if self.shadow_mode_end_date else None,
            "remaining_days": remaining_days,
            "message": f"Shadow mode active - {remaining_days} days remaining"
        }
    
    def enable_shadow_mode(self, duration_days: int = 14) -> bool:
        """Enable shadow mode for specified duration"""
        try:
            self.shadow_mode_enabled = True
            self.shadow_mode_duration_days = duration_days
            self.shadow_mode_start_date = datetime.now()
            self.shadow_mode_end_date = self.shadow_mode_start_date + timedelta(days=duration_days)
            
            logger.info(f"🔍 Shadow Mode ENABLED - Duration: {duration_days} days")
            logger.info(f"   Start: {self.shadow_mode_start_date.strftime('%Y-%m-%d %H:%M:%S')}")
            logger.info(f"   End: {self.shadow_mode_end_date.strftime('%Y-%m-%d %H:%M:%S')}")
            
            return True
        except Exception as e:
            logger.error(f"Failed to enable shadow mode: {e}")
            return False
    
    def disable_shadow_mode(self) -> bool:
        """Disable shadow mode immediately"""
        try:
            self.shadow_mode_enabled = False
            self.shadow_mode_start_date = None
            self.shadow_mode_end_date = None
            
            logger.info("📊 Shadow Mode DISABLED - Returning to standard intelligent exit mode")
            return True
        except Exception as e:
            logger.error(f"Failed to disable shadow mode: {e}")
            return False
    
    def log_decision_trace(
        self,
        ticket: int,
        symbol: str,
        decision_type: str,
        feature_vector: Dict[str, Any],
        decision_result: Dict[str, Any],
        reasoning: str = ""
    ) -> None:
        """
        Log full decision traces with feature vector hashes for error analysis.
        
        This provides comprehensive logging for debugging and performance analysis.
        """
        try:
            import hashlib
            import json
            
            # Create feature vector hash for quick lookup
            feature_json = json.dumps(feature_vector, sort_keys=True, default=str)
            feature_hash = hashlib.sha256(feature_json.encode()).hexdigest()[:16]
            
            # Create decision trace
            decision_trace = {
                "timestamp": datetime.now().isoformat(),
                "ticket": ticket,
                "symbol": symbol,
                "decision_type": decision_type,
                "feature_vector": feature_vector,
                "feature_hash": feature_hash,
                "decision_result": decision_result,
                "reasoning": reasoning,
                "shadow_mode_active": self.is_shadow_mode_active()
            }
            
            # Log to database if available
            if self.db_logger:
                try:
                    self.db_logger.log_action(
                        ticket=ticket,
                        symbol=symbol,
                        action_type="decision_trace",
                        details=decision_trace,
                        success=True
                    )
                except Exception as e:
                    logger.warning(f"Failed to log decision trace to database: {e}")
            
            # Log to console with hash for quick reference
            logger.debug(
                f"Decision Trace [{feature_hash}]: {decision_type} for {symbol} (ticket {ticket}) - "
                f"Result: {decision_result.get('action', 'none')} | Reasoning: {reasoning}"
            )
            
        except Exception as e:
            logger.error(f"Failed to log decision trace: {e}")


def create_exit_manager(
    mt5_service,
    binance_service=None,
    order_flow_service=None,
    storage_file: str = "data/intelligent_exits.json",
    check_interval: int = 30,
    advanced_provider=None,
    shadow_mode_enabled: bool = False,
    shadow_mode_duration_days: int = 14,
    db_logger=None
) -> IntelligentExitManager:
    """Factory: IntelligentExitManager with optional integrations.

    Parameters:
      - advanced_provider: object exposing either get_advanced_features(symbol)
        or get_multi(symbol) to refresh Advanced gates live each cycle.
    """
    mgr = IntelligentExitManager(
        mt5_service,
        storage_file=storage_file,
        check_interval=check_interval,
        binance_service=binance_service,
        order_flow_service=order_flow_service,
        shadow_mode_enabled=shadow_mode_enabled,
        shadow_mode_duration_days=shadow_mode_duration_days
    )
    
    # Set db_logger manually if provided
    if db_logger is not None:
        mgr.db_logger = db_logger
    if advanced_provider is not None:
        try:
            setattr(mgr, "advanced_provider", advanced_provider)
        except Exception:
            pass
    return mgr

