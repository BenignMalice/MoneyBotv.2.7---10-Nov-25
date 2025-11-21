"""
Auto Execution System - ChatGPT Trade Plan Monitor
Monitors conditions and executes trades automatically when conditions are met.
"""

import json
import sqlite3
import logging
import time
import threading
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Any
from pathlib import Path
import MetaTrader5 as mt5
import requests
from dataclasses import dataclass, asdict

logger = logging.getLogger(__name__)

@dataclass
class TradePlan:
    """Represents a trade plan with conditions to monitor"""
    plan_id: str
    symbol: str
    direction: str  # BUY or SELL
    entry_price: float
    stop_loss: float
    take_profit: float
    volume: float
    conditions: Dict[str, Any]  # Conditions to monitor
    created_at: str
    created_by: str  # "chatgpt" or "user"
    status: str  # "pending", "executed", "cancelled", "expired"
    expires_at: Optional[str] = None
    executed_at: Optional[str] = None
    ticket: Optional[int] = None
    notes: Optional[str] = None

class AutoExecutionSystem:
    """Monitors trade plans and executes when conditions are met"""
    
    def __init__(
        self,
        db_path: str = "data/auto_execution.db",
        check_interval: int = 30,
        mt5_service=None,
        m1_analyzer=None,
        m1_refresh_manager=None,
        m1_data_fetcher=None,
        asset_profiles=None,
        session_manager=None
    ):
        self.db_path = Path(db_path)
        self.check_interval = check_interval
        self.running = False
        self.monitor_thread = None
        
        # Initialize MT5 service (use provided or create new)
        if mt5_service is None:
            from infra.mt5_service import MT5Service
            self.mt5_service = MT5Service()
            # Don't connect here - will connect when needed
        else:
            self.mt5_service = mt5_service
        
        # M1 Microstructure Integration (optional)
        self.m1_analyzer = m1_analyzer
        self.m1_refresh_manager = m1_refresh_manager
        self.m1_data_fetcher = m1_data_fetcher
        self.asset_profiles = asset_profiles
        self.session_manager = session_manager
        
        # Dynamic Threshold Tuning (Phase 2.3)
        # Get threshold_manager from m1_analyzer if available, or accept as parameter
        self.threshold_manager = getattr(m1_analyzer, 'threshold_manager', None) if m1_analyzer else None
        
        # Real-Time Signal Learning (Phase 2.2)
        # Get signal_learner from m1_analyzer if available, or accept as parameter
        self.signal_learner = getattr(m1_analyzer, 'signal_learner', None) if m1_analyzer else None
        
        # Configuration for M1 integration (Phase 2.1.1)
        self.config = {
            'choch_detection': {
                'debug_confidence_weights': False,
                'use_rolling_mean': False
            },
            'm1_integration': {
                'enabled': True,
                'refresh_before_check': True,
                'stale_threshold_seconds': 180,
                'confidence_threshold': 60,
                'batch_refresh': True,
                'cache_duration_seconds': 30,
                'signal_stale_threshold_seconds': 300  # 5 minutes
            }
        }
        
        # M1 data cache for performance optimization (Phase 2.1.1)
        self._m1_data_cache: Dict[str, Dict[str, Any]] = {}  # symbol -> {data, timestamp, last_signal_timestamp}
        self._m1_cache_timestamps: Dict[str, float] = {}  # symbol -> cache timestamp
        self._last_signal_timestamps: Dict[str, str] = {}  # symbol -> last signal timestamp (for change detection)
        
        # Initialize database
        self._init_database()
        
        # Load existing plans
        self.plans = self._load_plans()
        
    def _init_database(self):
        """Initialize SQLite database for trade plans"""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS trade_plans (
                    plan_id TEXT PRIMARY KEY,
                    symbol TEXT NOT NULL,
                    direction TEXT NOT NULL,
                    entry_price REAL NOT NULL,
                    stop_loss REAL NOT NULL,
                    take_profit REAL NOT NULL,
                    volume REAL NOT NULL,
                    conditions TEXT NOT NULL,  -- JSON string
                    created_at TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    expires_at TEXT,
                    executed_at TEXT,
                    ticket INTEGER,
                    notes TEXT
                )
            """)
            
    def _load_plans(self) -> Dict[str, TradePlan]:
        """Load all pending trade plans from database"""
        plans = {}
        
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.execute("""
                SELECT * FROM trade_plans 
                WHERE status = 'pending' 
                AND (expires_at IS NULL OR expires_at > ?)
            """, (datetime.now().isoformat(),))
            
            for row in cursor.fetchall():
                # Ensure volume defaults to 0.01 if not specified or is 0
                volume = row[6] if row[6] and row[6] > 0 else 0.01
                
                plan = TradePlan(
                    plan_id=row[0],
                    symbol=row[1],
                    direction=row[2],
                    entry_price=row[3],
                    stop_loss=row[4],
                    take_profit=row[5],
                    volume=volume,
                    conditions=json.loads(row[7]),
                    created_at=row[8],
                    created_by=row[9],
                    status=row[10],
                    expires_at=row[11],
                    executed_at=row[12],
                    ticket=row[13],
                    notes=row[14]
                )
                plans[plan.plan_id] = plan
                
        return plans
    
    def add_plan(self, plan: TradePlan) -> bool:
        """Add a new trade plan to monitor"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("""
                    INSERT OR REPLACE INTO trade_plans 
                    (plan_id, symbol, direction, entry_price, stop_loss, take_profit, 
                     volume, conditions, created_at, created_by, status, expires_at, notes)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    plan.plan_id, plan.symbol, plan.direction, plan.entry_price,
                    plan.stop_loss, plan.take_profit, plan.volume, json.dumps(plan.conditions),
                    plan.created_at, plan.created_by, plan.status, plan.expires_at, plan.notes
                ))
                
            self.plans[plan.plan_id] = plan
            logger.info(f"Added trade plan {plan.plan_id} for {plan.symbol}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to add trade plan: {e}")
            return False
    
    def get_plan_by_id(self, plan_id: str) -> Optional[TradePlan]:
        """Get a trade plan by ID from database (works for any status)"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute("""
                    SELECT * FROM trade_plans WHERE plan_id = ?
                """, (plan_id,))
                row = cursor.fetchone()
                
                if row:
                    return TradePlan(
                        plan_id=row[0],
                        symbol=row[1],
                        direction=row[2],
                        entry_price=row[3],
                        stop_loss=row[4],
                        take_profit=row[5],
                        volume=row[6],
                        conditions=json.loads(row[7]),
                        created_at=row[8],
                        created_by=row[9],
                        status=row[10],
                        expires_at=row[11],
                        executed_at=row[12],
                        ticket=row[13],
                        notes=row[14]
                    )
            return None
        except Exception as e:
            logger.error(f"Failed to get plan {plan_id}: {e}")
            return None
    
    def cancel_plan(self, plan_id: str) -> bool:
        """Cancel a trade plan"""
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("""
                    UPDATE trade_plans 
                    SET status = 'cancelled' 
                    WHERE plan_id = ?
                """, (plan_id,))
                
            if plan_id in self.plans:
                del self.plans[plan_id]
                
            logger.info(f"Cancelled trade plan {plan_id}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to cancel trade plan: {e}")
            return False
    
    def _cancel_bracket_other_side(self, bracket_id: str, executed_plan_id: str) -> None:
        """
        Cancel the other side of a bracket trade when one side executes.
        
        Args:
            bracket_id: Bracket trade ID
            executed_plan_id: Plan ID that just executed
        """
        try:
            # Find all plans with this bracket_id
            plans_to_cancel = []
            for plan_id, plan in list(self.plans.items()):
                if plan.conditions.get("bracket_trade_id") == bracket_id and plan_id != executed_plan_id:
                    plans_to_cancel.append(plan_id)
            
            # Also check database for plans not in memory
            with sqlite3.connect(self.db_path) as conn:
                cursor = conn.execute("""
                    SELECT plan_id FROM trade_plans 
                    WHERE status = 'pending' 
                    AND json_extract(conditions, '$.bracket_trade_id') = ?
                    AND plan_id != ?
                """, (bracket_id, executed_plan_id))
                for row in cursor.fetchall():
                    plans_to_cancel.append(row[0])
            
            # Cancel the other side(s)
            for plan_id in plans_to_cancel:
                logger.info(f"Cancelling bracket trade other side: {plan_id} (bracket: {bracket_id})")
                self.cancel_plan(plan_id)
                
        except Exception as e:
            logger.error(f"Error cancelling bracket trade other side: {e}", exc_info=True)
    
    def _check_conditions(self, plan: TradePlan) -> bool:
        """Check if conditions for a trade plan are met"""
        try:
            # Ensure MT5 is connected
            if not self.mt5_service.connect():
                logger.error("Failed to connect to MT5")
                return False
                
            # Normalize symbol and ensure it's selected in MT5
            # Preserve case of suffix 'c' while uppercasing base symbol
            symbol_base = plan.symbol.upper().rstrip('Cc')
            if not plan.symbol.upper().endswith('C'):
                symbol_norm = symbol_base + 'c'  # lowercase 'c' for MT5
            else:
                symbol_norm = symbol_base + 'c'  # always use lowercase 'c'
            
            # Try symbol variations if first attempt fails (case sensitivity)
            symbol_variations = [
                symbol_norm,           # BTCUSDc (preferred)
                symbol_base + 'C',     # BTCUSDC (uppercase variant)
                plan.symbol.upper(),   # Original uppercased
                plan.symbol,           # Original as-is
            ]
            
            # Find valid symbol by trying to get quote
            symbol_norm_actual = None
            for sym_var in symbol_variations:
                try:
                    quote = self.mt5_service.get_quote(sym_var)
                    symbol_norm_actual = sym_var
                    if sym_var != symbol_variations[0]:
                        logger.debug(f"Symbol found as '{sym_var}' instead of '{symbol_variations[0]}'")
                    break
                except Exception:
                    continue
            
            if symbol_norm_actual is None:
                logger.warning(
                    f"Symbol '{plan.symbol}' not found in MT5 after trying variations: {symbol_variations}. "
                    f"Check that the symbol exists in your MT5 broker's Market Watch."
                )
                return False
            
            # Use the actual symbol name that worked
            symbol_norm = symbol_norm_actual
            
            # Get current price using MT5Service
            try:
                quote = self.mt5_service.get_quote(symbol_norm)
                current_bid = quote.bid
                current_ask = quote.ask
            except Exception as e:
                logger.warning(
                    f"No tick data for {symbol_norm} (normalized from {plan.symbol}). "
                    f"Error: {e}"
                )
                return False
                
            current_price = current_ask if plan.direction == "BUY" else current_bid
            
            # Helper: normalize numpy array to list of dicts
            def _normalize_candles(candles):
                """Convert numpy array to list of dictionaries, handle None/empty"""
                if candles is None:
                    return []
                if hasattr(candles, '__len__'):
                    if len(candles) == 0:
                        return []
                    # Convert numpy structured array to list of dicts
                    if not isinstance(candles, list):
                        try:
                            import numpy as np
                            # Check if it's a numpy structured array
                            if isinstance(candles, np.ndarray) and hasattr(candles.dtype, 'names') and candles.dtype.names:
                                # Convert each structured array element to dict
                                result = []
                                for candle in candles:
                                    # Convert numpy structured array to dict
                                    candle_dict = {}
                                    # Use dtype.names from the array, not the element
                                    for name in candles.dtype.names:
                                        try:
                                            value = candle[name]
                                            # Convert numeric fields to float
                                            if name in ['time', 'open', 'high', 'low', 'close', 'tick_volume', 'spread', 'real_volume']:
                                                candle_dict[name] = float(value)
                                            else:
                                                candle_dict[name] = value
                                        except (KeyError, IndexError, TypeError) as e:
                                            logger.debug(f"Error converting candle field {name}: {e}")
                                            continue
                                    if candle_dict:  # Only add if we got at least some fields
                                        result.append(candle_dict)
                                return result
                            else:
                                # Regular array - convert to list
                                return list(candles)
                        except (TypeError, ValueError, ImportError, AttributeError) as e:
                            logger.debug(f"Error normalizing candles: {e}")
                            return []
                return candles if isinstance(candles, list) else []
            
            # Helper: fetch recent candles for a timeframe
            def _get_recent_candles(symbol: str, timeframe: str = "M5", count: int = 50):
                tf_map = {
                    "M1": mt5.TIMEFRAME_M1,
                    "M5": mt5.TIMEFRAME_M5,
                    "M15": mt5.TIMEFRAME_M15,
                    "M30": mt5.TIMEFRAME_M30,
                    "H1": mt5.TIMEFRAME_H1,
                    "H4": mt5.TIMEFRAME_H4,
                    "D1": mt5.TIMEFRAME_D1,
                }
                tf = tf_map.get(timeframe.upper(), mt5.TIMEFRAME_M5)
                rates = mt5.copy_rates_from_pos(symbol, tf, 0, max(10, count))
                return _normalize_candles(rates)

            # Helper: simple swing detection for BOS/CHOCH
            def _detect_bos(candles, direction: str) -> bool:
                # Require minimum candles
                candles = _normalize_candles(candles)
                if len(candles) < 10:
                    return False
                # All candles should be dicts after normalization
                highs = [c['high'] for c in candles]
                lows = [c['low'] for c in candles]
                closes = [c['close'] for c in candles]
                # Find recent swing highs/lows using a simple window
                window = 3
                swing_highs = []
                swing_lows = []
                for i in range(window, len(highs) - window):
                    if highs[i] == max(highs[i-window:i+window+1]):
                        swing_highs.append((i, highs[i]))
                    if lows[i] == min(lows[i-window:i+window+1]):
                        swing_lows.append((i, lows[i]))
                if direction == "bull":
                    if not swing_highs:
                        return False
                    last_sh_index, last_sh = swing_highs[-1]
                    # BOS if latest close breaks last swing high
                    return closes[-1] > last_sh
                else:
                    if not swing_lows:
                        return False
                    last_sl_index, last_sl = swing_lows[-1]
                    return closes[-1] < last_sl

            # Determine structure timeframe from conditions
            structure_tf = (
                plan.conditions.get("structure_tf")
                or plan.conditions.get("timeframe")
                or plan.conditions.get("tf")
                or "M5"
            )

            # Check price conditions
            if "price_above" in plan.conditions:
                if current_price <= plan.conditions["price_above"]:
                    return False
                    
            if "price_below" in plan.conditions:
                if current_price >= plan.conditions["price_below"]:
                    return False
                    
            if "price_near" in plan.conditions:
                target_price = plan.conditions["price_near"]
                # Get tolerance from conditions, or auto-calculate if missing
                tolerance = plan.conditions.get("tolerance")
                if tolerance is None:
                    from infra.tolerance_helper import get_price_tolerance
                    tolerance = get_price_tolerance(plan.symbol)
                if abs(current_price - target_price) > tolerance:
                    return False
            
            # Check structure conditions (BOS/CHOCH heuristic)
            if plan.conditions.get("choch_bull") or plan.conditions.get("choch_bear"):
                candles = _get_recent_candles(symbol_norm, timeframe=structure_tf, count=100)
                candles = _normalize_candles(candles)
                if plan.conditions.get("choch_bull"):
                    if not _detect_bos(candles, "bull"):
                        return False
                if plan.conditions.get("choch_bear"):
                    if not _detect_bos(candles, "bear"):
                        return False
            
            # Check rejection wick conditions
            if plan.conditions.get("rejection_wick"):
                candles = _get_recent_candles(symbol_norm, timeframe=structure_tf, count=3)
                candles = _normalize_candles(candles)
                if not candles:
                    return False
                c = candles[-1]
                # All candles should be dicts after normalization
                o = c['open']
                h = c['high']
                l = c['low']
                cl = c['close']
                body = abs(cl - o)
                upper_wick = max(0.0, h - max(cl, o))
                lower_wick = max(0.0, min(cl, o) - l)
                wick_ratio = max(upper_wick, lower_wick) / (body if body > 1e-9 else 1e-9)
                min_wick_ratio = plan.conditions.get("min_wick_ratio", 2.0)
                near_entry_ok = True
                if "price_near" in plan.conditions:
                    tol = plan.conditions.get("tolerance")
                    if tol is None:
                        from infra.tolerance_helper import get_price_tolerance
                        tol = get_price_tolerance(plan.symbol)
                    near_entry_ok = abs(current_price - plan.entry_price) <= tol
                if wick_ratio < min_wick_ratio or not near_entry_ok:
                    return False
            
            # Check order block conditions (M1-M5 validated)
            if plan.conditions.get("order_block"):
                if not self.m1_analyzer or not self.m1_data_fetcher:
                    logger.warning(f"Order block plan {plan.plan_id} requires M1 components (not available)")
                    return False
                
                try:
                    # Fetch M1 data
                    m1_candles = self.m1_data_fetcher.fetch_m1_data(symbol_norm, count=200)
                    if not m1_candles or len(m1_candles) < 50:
                        logger.debug(f"Insufficient M1 data for order block check on {symbol_norm}")
                        return False
                    
                    # Get M5 candles for HTF validation
                    m5_candles = _get_recent_candles(symbol_norm, timeframe="M5", count=100)
                    m5_candles = _normalize_candles(m5_candles)
                    
                    # Analyze M1 microstructure
                    m1_analysis = self.m1_analyzer.analyze_microstructure(
                        symbol=symbol_norm,
                        candles=m1_candles,
                        current_price=current_price,
                        higher_timeframe_data={"M5": m5_candles} if m5_candles else None
                    )
                    
                    if not m1_analysis or not m1_analysis.get('available'):
                        logger.debug(f"M1 analysis unavailable for order block check on {symbol_norm}")
                        return False
                    
                    # Get order blocks from analysis
                    order_blocks = m1_analysis.get('order_blocks', [])
                    if not order_blocks:
                        logger.debug(f"No order blocks detected for {symbol_norm}")
                        return False
                    
                    # Filter by direction if specified
                    ob_type = plan.conditions.get("order_block_type", "auto").lower()
                    expected_direction = None
                    if ob_type == "bull":
                        expected_direction = "BULLISH"
                    elif ob_type == "bear":
                        expected_direction = "BEARISH"
                    elif ob_type == "auto":
                        # Auto-detect: match plan direction
                        expected_direction = "BULLISH" if plan.direction == "BUY" else "BEARISH"
                    
                    # Find matching order blocks
                    matching_obs = []
                    for ob in order_blocks:
                        ob_direction = ob.get('type', '').upper()
                        if expected_direction and ob_direction != expected_direction:
                            continue
                        matching_obs.append(ob)
                    
                    if not matching_obs:
                        logger.debug(f"No matching order blocks found for {symbol_norm} (expected: {expected_direction})")
                        return False
                    
                    # Validate the most recent matching order block using 10-parameter checklist
                    # Import alert monitor validation logic (reuse the same validation)
                    from infra.alert_monitor import AlertMonitor
                    from infra.custom_alerts import CustomAlertManager
                    
                    # Create a temporary alert monitor instance for validation
                    alert_monitor = AlertMonitor(
                        CustomAlertManager(),
                        self.mt5_service,
                        m1_data_fetcher=self.m1_data_fetcher,
                        m1_analyzer=self.m1_analyzer,
                        session_manager=getattr(self, 'session_manager', None)
                    )
                    
                    # Get M5 data dict format
                    m5_data = None
                    if m5_candles:
                        m5_data = {
                            "highs": [c['high'] if isinstance(c, dict) else c.high for c in m5_candles[-20:]],
                            "lows": [c['low'] if isinstance(c, dict) else c.low for c in m5_candles[-20:]],
                            "closes": [c['close'] if isinstance(c, dict) else c.close for c in m5_candles[-20:]],
                            "opens": [c['open'] if isinstance(c, dict) else c.open for c in m5_candles[-20:]]
                        }
                    
                    # Validate the most recent matching OB
                    latest_ob = matching_obs[-1]
                    validation_result = alert_monitor._validate_order_block(
                        ob=latest_ob,
                        m1_candles=m1_candles,
                        m5_candles=m5_candles,
                        m1_analysis=m1_analysis,
                        m5_data=m5_data,
                        symbol_norm=symbol_norm,
                        current_price=current_price
                    )
                    
                    if not validation_result or not validation_result.get('valid'):
                        logger.debug(f"Order block validation failed for {symbol_norm}")
                        return False
                    
                    # Check minimum validation score
                    min_score = plan.conditions.get("min_validation_score", 60)
                    validation_score = validation_result.get('score', 0)
                    if validation_score < min_score:
                        logger.debug(f"Order block validation score too low: {validation_score} < {min_score}")
                        return False
                    
                    # Check if OB zone is near entry price (if price_near condition exists)
                    if "price_near" in plan.conditions:
                        ob_range = latest_ob.get('price_range', [])
                        if ob_range and len(ob_range) >= 2:
                            ob_low = ob_range[0]
                            ob_high = ob_range[1]
                            tolerance = plan.conditions.get("tolerance")
                            if tolerance is None:
                                from infra.tolerance_helper import get_price_tolerance
                                tolerance = get_price_tolerance(plan.symbol)
                            
                            # Check if entry price is within OB zone or near it
                            entry_in_zone = ob_low <= plan.entry_price <= ob_high
                            entry_near_zone = (abs(plan.entry_price - ob_low) <= tolerance) or (abs(plan.entry_price - ob_high) <= tolerance)
                            
                            if not (entry_in_zone or entry_near_zone):
                                logger.debug(f"Entry price {plan.entry_price} not near OB zone [{ob_low}, {ob_high}]")
                                return False
                    
                    logger.info(f"Order block validated for {symbol_norm}: score {validation_score}/{100}, type {latest_ob.get('type')}")
                    # Order block condition met
                    
                except Exception as e:
                    logger.error(f"Error checking order block condition for {symbol_norm}: {e}", exc_info=True)
                    return False
            
            # Check liquidity sweep condition
            if plan.conditions.get("liquidity_sweep"):
                if not self.m1_analyzer or not self.m1_data_fetcher:
                    logger.warning(f"Liquidity sweep plan {plan.plan_id} requires M1 components (not available)")
                    return False
                
                try:
                    # Fetch M1 data
                    m1_candles = self.m1_data_fetcher.fetch_m1_data(symbol_norm, count=200)
                    if not m1_candles or len(m1_candles) < 50:
                        logger.debug(f"Insufficient M1 data for liquidity sweep check on {symbol_norm}")
                        return False
                    
                    # Analyze M1 microstructure
                    m1_analysis = self.m1_analyzer.analyze_microstructure(
                        symbol=symbol_norm,
                        candles=m1_candles,
                        current_price=current_price
                    )
                    
                    if not m1_analysis or not m1_analysis.get('available'):
                        logger.debug(f"M1 analysis unavailable for liquidity sweep check on {symbol_norm}")
                        return False
                    
                    # Check for liquidity sweep using existing method
                    sweep_detected = self._detect_liquidity_sweep(plan, m1_analysis, current_price)
                    if not sweep_detected:
                        logger.debug(f"No liquidity sweep detected for {symbol_norm}")
                        return False
                    
                    logger.info(f"Liquidity sweep detected for {symbol_norm}")
                except Exception as e:
                    logger.error(f"Error checking liquidity sweep condition for {symbol_norm}: {e}", exc_info=True)
                    return False
            
            # Check VWAP deviation condition
            if "vwap_deviation" in plan.conditions:
                deviation_threshold = plan.conditions.get("vwap_deviation_threshold", 2.0)  # Default 2σ
                deviation_direction = plan.conditions.get("vwap_deviation_direction", "any")  # "above", "below", "any"
                
                try:
                    # Get M1 data for VWAP
                    if self.m1_analyzer and self.m1_data_fetcher:
                        m1_candles = self.m1_data_fetcher.fetch_m1_data(symbol_norm, count=200)
                        if m1_candles and len(m1_candles) >= 50:
                            m1_analysis = self.m1_analyzer.analyze_microstructure(
                                symbol=symbol_norm,
                                candles=m1_candles,
                                current_price=current_price
                            )
                            
                            if m1_analysis and m1_analysis.get('available'):
                                vwap_data = m1_analysis.get('vwap', {})
                                vwap_price = vwap_data.get('value')
                                vwap_std = vwap_data.get('std', 0)
                                
                                if vwap_price and vwap_std > 0:
                                    deviation = abs(current_price - vwap_price) / vwap_std
                                    
                                    # Check threshold
                                    if deviation < deviation_threshold:
                                        logger.debug(f"VWAP deviation too low: {deviation:.2f}σ < {deviation_threshold}σ")
                                        return False
                                    
                                    # Check direction if specified
                                    if deviation_direction == "above" and current_price < vwap_price:
                                        logger.debug(f"VWAP deviation direction mismatch: price below VWAP but 'above' required")
                                        return False
                                    elif deviation_direction == "below" and current_price > vwap_price:
                                        logger.debug(f"VWAP deviation direction mismatch: price above VWAP but 'below' required")
                                        return False
                                    
                                    logger.info(f"VWAP deviation condition met: {deviation:.2f}σ ({deviation_direction})")
                                else:
                                    logger.warning(f"VWAP data not available for {symbol_norm}")
                                    return False
                            else:
                                logger.warning(f"M1 analysis not available for VWAP deviation check")
                                return False
                        else:
                            logger.warning(f"Insufficient M1 data for VWAP deviation check")
                            return False
                    else:
                        logger.warning(f"M1 components not available for VWAP deviation check")
                        return False
                except Exception as e:
                    logger.error(f"Error checking VWAP deviation condition: {e}", exc_info=True)
                    return False
            
            # Check EMA slope condition
            if "ema_slope" in plan.conditions:
                ema_period = plan.conditions.get("ema_period", 200)  # Default EMA200
                ema_timeframe = plan.conditions.get("ema_timeframe", "H1")  # Default H1
                slope_direction = plan.conditions.get("ema_slope_direction", "any")  # "bullish", "bearish", "any"
                min_slope_pct = plan.conditions.get("min_ema_slope_pct", 0.0)  # Minimum slope percentage
                
                try:
                    # Get candles for EMA calculation
                    candles = _get_recent_candles(symbol_norm, timeframe=ema_timeframe, count=ema_period + 20)
                    candles = _normalize_candles(candles)
                    if len(candles) < ema_period + 5:
                        logger.warning(f"Insufficient candles for EMA slope check: {len(candles) if candles else 0} < {ema_period + 5}")
                        return False
                    
                    # Calculate EMA
                    closes = [c['close'] if isinstance(c, dict) else c.close for c in candles]
                    
                    # Simple EMA calculation
                    multiplier = 2.0 / (ema_period + 1)
                    ema_values = []
                    ema = closes[0]  # Start with first close
                    
                    for close in closes[1:]:
                        ema = (close - ema) * multiplier + ema
                        ema_values.append(ema)
                    
                    if len(ema_values) < 2:
                        logger.warning("Insufficient EMA values for slope calculation")
                        return False
                    
                    # Calculate slope (percentage change over last N periods)
                    lookback = min(10, len(ema_values))
                    ema_current = ema_values[-1]
                    ema_previous = ema_values[-lookback]
                    
                    if ema_previous == 0:
                        slope_pct = 0.0
                    else:
                        slope_pct = ((ema_current - ema_previous) / ema_previous) * 100
                    
                    # Check minimum slope
                    if abs(slope_pct) < min_slope_pct:
                        logger.debug(f"EMA slope too low: {slope_pct:.2f}% < {min_slope_pct}%")
                        return False
                    
                    # Check direction
                    is_bullish = slope_pct > 0
                    if slope_direction == "bullish" and not is_bullish:
                        logger.debug(f"EMA slope direction mismatch: {slope_pct:.2f}% (bearish) but 'bullish' required")
                        return False
                    elif slope_direction == "bearish" and is_bullish:
                        logger.debug(f"EMA slope direction mismatch: {slope_pct:.2f}% (bullish) but 'bearish' required")
                        return False
                    
                    logger.info(f"EMA slope condition met: {slope_pct:.2f}% ({'bullish' if is_bullish else 'bearish'})")
                except Exception as e:
                    logger.error(f"Error checking EMA slope condition: {e}", exc_info=True)
                    return False
            
            # Check volatility state condition
            if "volatility_state" in plan.conditions:
                required_state = plan.conditions.get("volatility_state")  # "CONTRACTING", "EXPANDING", "STABLE"
                
                try:
                    # Get M1 data for volatility state
                    if self.m1_analyzer and self.m1_data_fetcher:
                        m1_candles = self.m1_data_fetcher.fetch_m1_data(symbol_norm, count=200)
                        if m1_candles and len(m1_candles) >= 50:
                            m1_analysis = self.m1_analyzer.analyze_microstructure(
                                symbol=symbol_norm,
                                candles=m1_candles,
                                current_price=current_price
                            )
                            
                            if m1_analysis and m1_analysis.get('available'):
                                volatility_state = m1_analysis.get('volatility_state', 'UNKNOWN')
                                
                                if volatility_state.upper() != required_state.upper():
                                    logger.debug(f"Volatility state mismatch: {volatility_state} != {required_state}")
                                    return False
                                
                                logger.info(f"Volatility state condition met: {volatility_state}")
                            else:
                                logger.warning(f"M1 analysis not available for volatility state check")
                                return False
                        else:
                            logger.warning(f"Insufficient M1 data for volatility state check")
                            return False
                    else:
                        logger.warning(f"M1 components not available for volatility state check")
                        return False
                except Exception as e:
                    logger.error(f"Error checking volatility state condition: {e}", exc_info=True)
                    return False
            
            # Check time conditions
            if "time_after" in plan.conditions:
                target_time = datetime.fromisoformat(plan.conditions["time_after"])
                if datetime.now() < target_time:
                    return False
                    
            if "time_before" in plan.conditions:
                target_time = datetime.fromisoformat(plan.conditions["time_before"])
                if datetime.now() > target_time:
                    return False
            
            # Check volatility conditions
            volatility_conditions_met = True
            
            # Helper: Calculate ATR from candles
            def _calculate_atr(candles, period: int = 14) -> Optional[float]:
                """Calculate Average True Range"""
                if not candles or len(candles) < period + 1:
                    return None
                try:
                    tr_values = []
                    for i in range(1, min(len(candles), period + 10)):
                        c = candles[i]
                        prev_c = candles[i-1]
                        
                        h = c['high'] if isinstance(c, dict) else c.high
                        l = c['low'] if isinstance(c, dict) else c.low
                        prev_close = prev_c['close'] if isinstance(prev_c, dict) else prev_c.close
                        
                        tr1 = h - l
                        tr2 = abs(h - prev_close)
                        tr3 = abs(l - prev_close)
                        tr = max(tr1, tr2, tr3)
                        tr_values.append(tr)
                    
                    if len(tr_values) < period:
                        return None
                    
                    # Calculate ATR as SMA of TR
                    atr = sum(tr_values[-period:]) / period
                    return float(atr)
                except Exception as e:
                    logger.error(f"Error calculating ATR: {e}")
                    return None
            
            # Helper: Calculate Bollinger Bands width in ATR-equivalent units
            def _calculate_bb_width_atr(candles, period: int = 20, std_dev: float = 2.0) -> Optional[float]:
                """Calculate Bollinger Bands width in ATR-equivalent units"""
                if not candles or len(candles) < period:
                    return None
                try:
                    # Get closes
                    closes = [c['close'] if isinstance(c, dict) else c.close for c in candles[-period:]]
                    
                    # Calculate SMA and std dev
                    sma = sum(closes) / len(closes)
                    variance = sum((x - sma) ** 2 for x in closes) / len(closes)
                    std = variance ** 0.5
                    
                    # Upper and lower bands
                    upper = sma + (std * std_dev)
                    lower = sma - (std * std_dev)
                    bb_width = upper - lower
                    
                    # Calculate ATR for normalization
                    atr = _calculate_atr(candles, period=period) or 1.0
                    
                    # Return BB width in ATR-equivalent units
                    return float(bb_width / atr) if atr > 0 else None
                except Exception as e:
                    logger.error(f"Error calculating BB width: {e}")
                    return None
            
            # Check volatility thresholds with 2-of-3 rule
            volatility_triggers = []
            
            # ATR(5m) threshold check
            if "atr_5m_threshold" in plan.conditions:
                m5_candles = _get_recent_candles(symbol_norm, timeframe="M5", count=20)
                m5_candles = _normalize_candles(m5_candles)
                atr_5m = _calculate_atr(m5_candles, period=14)
                threshold = plan.conditions["atr_5m_threshold"]
                if atr_5m is not None:
                    atr_met = atr_5m > threshold
                    volatility_triggers.append(("ATR(5m)", atr_met, f"{atr_5m:.2f} > {threshold}"))
                    logger.debug(f"ATR(5m): {atr_5m:.2f} vs threshold {threshold} = {atr_met}")
                else:
                    logger.warning(f"Could not calculate ATR(5m) for {plan.symbol}")
            
            # VIX threshold check
            if "vix_threshold" in plan.conditions:
                try:
                    from infra.market_indices_service import create_market_indices_service
                    indices = create_market_indices_service()
                    vix_data = indices.get_vix()
                    vix_price = vix_data.get('price')
                    threshold = plan.conditions["vix_threshold"]
                    if vix_price is not None:
                        vix_met = vix_price > threshold
                        volatility_triggers.append(("VIX", vix_met, f"{vix_price:.2f} > {threshold}"))
                        logger.debug(f"VIX: {vix_price:.2f} vs threshold {threshold} = {vix_met}")
                    else:
                        logger.warning("Could not fetch VIX data")
                except Exception as e:
                    logger.error(f"Error fetching VIX: {e}")
            
            # BB Width threshold check
            if "bb_width_threshold" in plan.conditions:
                m5_candles = _get_recent_candles(symbol_norm, timeframe="M5", count=30)
                m5_candles = _normalize_candles(m5_candles)
                bb_width = _calculate_bb_width_atr(m5_candles, period=20, std_dev=2.0)
                threshold = plan.conditions["bb_width_threshold"]
                if bb_width is not None:
                    bb_met = bb_width > threshold
                    volatility_triggers.append(("BB Width", bb_met, f"{bb_width:.2f} > {threshold}"))
                    logger.debug(f"BB Width: {bb_width:.2f} vs threshold {threshold} = {bb_met}")
                else:
                    logger.warning(f"Could not calculate BB Width for {plan.symbol}")
            
            # Apply 2-of-3 rule if volatility triggers are defined
            if volatility_triggers:
                met_count = sum(1 for _, met, _ in volatility_triggers if met)
                required = plan.conditions.get("volatility_trigger_rule", 2)  # Default: 2 of 3
                volatility_conditions_met = met_count >= required
                
                trigger_status = ", ".join([f"{name}: {'✅' if met else '❌'}" for name, met, _ in volatility_triggers])
                logger.info(f"Volatility check for {plan.plan_id}: {met_count}/{len(volatility_triggers)} met ({trigger_status})")
                
                if not volatility_conditions_met:
                    logger.debug(f"Volatility conditions not met: {met_count}/{len(volatility_triggers)} < {required}")
                    return False
            
            # Legacy min/max volatility (if present)
            if "min_volatility" in plan.conditions:
                # Use ATR as proxy for volatility
                m5_candles = _get_recent_candles(symbol_norm, timeframe="M5", count=20)
                m5_candles = _normalize_candles(m5_candles)
                atr = _calculate_atr(m5_candles, period=14)
                if atr is not None and atr < plan.conditions["min_volatility"]:
                    logger.debug(f"Volatility too low: ATR {atr:.2f} < {plan.conditions['min_volatility']}")
                    return False
                    
            if "max_volatility" in plan.conditions:
                # Use ATR as proxy for volatility
                m5_candles = _get_recent_candles(symbol_norm, timeframe="M5", count=20)
                m5_candles = _normalize_candles(m5_candles)
                atr = _calculate_atr(m5_candles, period=14)
                if atr is not None and atr > plan.conditions["max_volatility"]:
                    logger.debug(f"Volatility too high: ATR {atr:.2f} > {plan.conditions['max_volatility']}")
                    return False
            
            # Check for immediate execution flag
            if "execute_immediately" in plan.conditions and plan.conditions["execute_immediately"]:
                logger.info(f"Plan {plan.plan_id} marked for immediate execution")
                return True
            
            # Check for range scalping confluence (special condition)
            if plan.conditions.get("plan_type") == "range_scalp" or "range_scalp_confluence" in plan.conditions:
                min_confluence = plan.conditions.get("range_scalp_confluence", 80)
                
                try:
                    # Import range scalping analysis
                    from infra.range_scalping_analysis import analyse_range_scalp_opportunity
                    from infra.indicator_bridge import IndicatorBridge
                    from infra.feature_builder_advanced import build_features_advanced
                    
                    logger.debug(f"Checking range scalping confluence for {symbol_norm} (min: {min_confluence})")
                    
                    # Initialize indicator bridge
                    bridge = IndicatorBridge(None)
                    
                    # Get multi-timeframe data
                    all_timeframe_data = bridge.get_multi(symbol_norm)
                    m5_data = all_timeframe_data.get("M5")
                    m15_data = all_timeframe_data.get("M15")
                    h1_data = all_timeframe_data.get("H1")
                    
                    if not all([m5_data, m15_data, h1_data]):
                        logger.warning(f"Insufficient data for range scalping check on {symbol_norm}")
                        return False
                    
                    # Prepare indicators
                    indicators = {
                        "rsi": m5_data.get("indicators", {}).get("rsi", 50),
                        "bb_upper": m5_data.get("indicators", {}).get("bb_upper"),
                        "bb_lower": m5_data.get("indicators", {}).get("bb_lower"),
                        "bb_middle": m5_data.get("indicators", {}).get("bb_middle"),
                        "adx_h1": h1_data.get("indicators", {}).get("adx", 20),
                        "atr_5m": m5_data.get("indicators", {}).get("atr14", 0)
                    }
                    
                    # Get MT5 service for market data
                    from infra.mt5_service import MT5Service
                    mt5_service = MT5Service()
                    
                    # Prepare market_data
                    market_data = {
                        "current_price": current_price,
                        "atr": indicators.get("atr_5m", 0) or 0,
                        "atr_5m": indicators.get("atr_5m", 0) or 0,
                        "m15_df": m15_data.get("df") if m15_data else None,
                        "mt5_service": mt5_service
                    }
                    
                    # Run range scalping analysis (synchronously for now)
                    import asyncio
                    try:
                        loop = asyncio.get_event_loop()
                    except RuntimeError:
                        loop = asyncio.new_event_loop()
                        asyncio.set_event_loop(loop)
                    
                    result = loop.run_until_complete(
                        analyse_range_scalp_opportunity(
                            symbol=symbol_norm,
                            check_risk_filters=True,
                            market_data=market_data,
                            indicators=indicators
                        )
                    )
                    
                    # Extract confluence score from result
                    risk_checks = result.get("risk_checks", {})
                    confluence_score = risk_checks.get("confluence_score", 0)
                    
                    logger.debug(f"Range scalping confluence check: {confluence_score} >= {min_confluence}?")
                    
                    # Check if confluence meets threshold
                    if confluence_score < min_confluence:
                        logger.debug(f"Confluence too low: {confluence_score} < {min_confluence}")
                        return False
                    
                    # Check for structure confirmation if required
                    if plan.conditions.get("structure_confirmation"):
                        structure_tf = plan.conditions.get("structure_timeframe", "M15")
                        candles = _get_recent_candles(symbol_norm, timeframe=structure_tf, count=100)
                        
                        # Check for CHOCH/BOS based on direction
                        if plan.direction == "BUY":
                            # Need bullish structure (CHOCH Bull or BOS Bull)
                            choch_bull = _detect_bos(candles, "bull")
                            if not choch_bull:
                                logger.debug(f"Structure confirmation not met for BUY: no bullish CHOCH/BOS on {structure_tf}")
                                return False
                        else:  # SELL
                            # Need bearish structure (CHOCH Bear or BOS Bear)
                            choch_bear = _detect_bos(candles, "bear")
                            if not choch_bear:
                                logger.debug(f"Structure confirmation not met for SELL: no bearish CHOCH/BOS on {structure_tf}")
                                return False
                        
                        logger.debug(f"Structure confirmation met: CHOCH/BOS detected on {structure_tf}")
                    
                    # Check price near entry (already checked above if price_near is in conditions)
                    if "price_near" in plan.conditions:
                        target_price = plan.conditions["price_near"]
                        tolerance = plan.conditions.get("tolerance")
                        if tolerance is None:
                            from infra.tolerance_helper import get_price_tolerance
                            tolerance = get_price_tolerance(plan.symbol)
                        if abs(current_price - target_price) > tolerance:
                            logger.debug(f"Price not near entry: {current_price} vs {target_price} (±{tolerance})")
                            return False
                    
                    logger.info(f"✅ Range scalping conditions met: confluence={confluence_score}, structure confirmed, price near entry")
                    return True
                    
                except Exception as e:
                    logger.error(f"Error checking range scalping confluence: {e}", exc_info=True)
                    return False
            
            # Only execute if there are actual conditions to check
            # If no conditions are specified, don't execute automatically
            has_conditions = any([
                "price_above" in plan.conditions,
                "price_below" in plan.conditions,
                "price_near" in plan.conditions,
                "choch_bear" in plan.conditions,
                "choch_bull" in plan.conditions,
                "rejection_wick" in plan.conditions,
                "time_after" in plan.conditions,
                "time_before" in plan.conditions,
                "min_volatility" in plan.conditions,
                "max_volatility" in plan.conditions,
                "atr_5m_threshold" in plan.conditions,
                "vix_threshold" in plan.conditions,
                "bb_width_threshold" in plan.conditions,
                "execute_immediately" in plan.conditions,
                "range_scalp_confluence" in plan.conditions,
                plan.conditions.get("plan_type") == "range_scalp"
            ])
            
            if not has_conditions:
                logger.warning(f"Plan {plan.plan_id} has no conditions specified - skipping execution")
                return False
            
            # M1 Microstructure Validation (Phase 2.1)
            if self.m1_analyzer and plan.symbol:
                m1_validation_passed = self._validate_m1_conditions(plan, symbol_norm)
                if not m1_validation_passed:
                    return False
            
            # If we get here, all conditions are met
            return True
            
        except Exception as e:
            logger.error(f"Error checking conditions for plan {plan.plan_id}: {e}")
            return False
    
    def _validate_m1_conditions(self, plan: TradePlan, symbol_norm: str) -> bool:
        """
        Validate M1 microstructure conditions for a trade plan.
        
        Args:
            plan: Trade plan to validate
            symbol_norm: Normalized symbol name
            
        Returns:
            True if M1 conditions are met, False otherwise
        """
        try:
            # Refresh M1 data if stale
            if self.m1_refresh_manager:
                if self.m1_refresh_manager.check_and_refresh_stale(symbol_norm, max_age_seconds=180):
                    logger.debug(f"Refreshed M1 data for {symbol_norm}")
            
            # Performance Optimization: Check cache first (Phase 2.1.1)
            m1_data = self._get_cached_m1_data(symbol_norm)
            
            if not m1_data:
                # Get M1 data
                if not self.m1_data_fetcher:
                    return True  # Skip M1 validation if fetcher not available
                
                m1_candles = self.m1_data_fetcher.fetch_m1_data(symbol_norm, count=200)
                if not m1_candles or len(m1_candles) < 50:
                    logger.debug(f"Insufficient M1 data for {symbol_norm}, skipping M1 validation")
                    return True  # Don't block execution if M1 data unavailable
                
                # Get current price for validation
                current_price = plan.entry_price  # Default to entry price
                try:
                    if self.mt5_service.connect():
                        quote = self.mt5_service.get_quote(symbol_norm)
                        current_price = quote.ask if plan.direction == "BUY" else quote.bid
                except:
                    pass  # Use entry price as fallback
                
                # Analyze M1 microstructure
                m1_data = self.m1_analyzer.analyze_microstructure(
                    symbol=symbol_norm,
                    candles=m1_candles,
                    current_price=current_price
                )
                
                # Cache the data
                if m1_data:
                    self._cache_m1_data(symbol_norm, m1_data)
            
            if not m1_data or not m1_data.get('available'):
                logger.debug(f"M1 analysis unavailable for {symbol_norm}, skipping M1 validation")
                return True  # Don't block execution if M1 analysis unavailable
            
            # Check M1-specific conditions
            m1_conditions_met = self._check_m1_conditions(plan, m1_data)
            if not m1_conditions_met:
                logger.debug(f"M1 conditions not met for plan {plan.plan_id}")
                return False
            
            # Enhanced validations (Phase 2.1)
            # Rejection wick validation
            if not self._validate_rejection_wick(plan, m1_data, current_price):
                logger.debug(f"Rejection wick validation failed for plan {plan.plan_id}")
                return False
            
            # VWAP + Microstructure combo validation
            if plan.conditions.get('require_vwap_microstructure_combo', False):
                if not self._validate_vwap_microstructure_combo(plan, m1_data):
                    logger.debug(f"VWAP/Microstructure combo validation failed for plan {plan.plan_id}")
                    return False
            
            # Liquidity sweep detection (informational, doesn't block)
            liquidity_sweep = self._detect_liquidity_sweep(plan, m1_data, current_price)
            if liquidity_sweep:
                logger.info(f"Liquidity sweep detected for {plan.plan_id} - consider tighter stop-loss")
            
            # Confidence weighting validation (Phase 2.1.1)
            use_rolling_mean = self.config.get('choch_detection', {}).get('use_rolling_mean', False)
            confidence = self._calculate_m1_confidence(m1_data, symbol_norm, use_rolling_mean=use_rolling_mean)
            
            # Get symbol-specific threshold
            threshold = 60  # Default (reduced from 70%)
            if self.asset_profiles:
                threshold = self.asset_profiles.get_confluence_minimum(symbol_norm)
            
            # Check confidence against threshold
            if confidence < threshold:
                logger.debug(
                    f"Plan {plan.plan_id}: M1 confidence {confidence:.1f} < threshold {threshold} "
                    f"(Symbol: {symbol_norm})"
                )
                return False
            
            # Get session context for logging
            session_context = m1_data.get('session_context', {})
            current_session = session_context.get('session', 'LONDON')
            
            # Check dynamic threshold
            dynamic_threshold = m1_data.get('dynamic_threshold')
            threshold_calc = m1_data.get('threshold_calculation', {})
            
            if dynamic_threshold:
                base_confluence = m1_data.get('microstructure_confluence', {}).get('score', 0)
                if base_confluence < dynamic_threshold:
                    logger.debug(
                        f"Plan {plan.plan_id}: Confluence {base_confluence:.1f} < dynamic threshold {dynamic_threshold:.1f} "
                        f"(Symbol: {symbol_norm}, ATR Ratio: {threshold_calc.get('atr_ratio', 1.0):.2f}, "
                        f"Session: {threshold_calc.get('session', 'UNKNOWN')}, "
                        f"Base: {threshold_calc.get('base_confidence', 60)}, "
                        f"Bias: {threshold_calc.get('session_bias', 1.0):.2f})"
                    )
                    return False
                else:
                    logger.info(
                        f"Plan {plan.plan_id}: Dynamic threshold check passed - "
                        f"Confluence {base_confluence:.1f} >= Threshold {dynamic_threshold:.1f} "
                        f"(ATR: {threshold_calc.get('atr_ratio', 1.0):.2f}x, Session: {threshold_calc.get('session', 'UNKNOWN')})"
                    )
            else:
                # Fallback: Compute dynamic threshold on-the-fly if not in M1 data (Phase 2.3)
                if self.threshold_manager and self.session_manager:
                    try:
                        # Calculate ATR ratio
                        atr_current = m1_data.get('volatility', {}).get('atr', 0)
                        atr_median = m1_data.get('volatility', {}).get('atr_median', atr_current)
                        atr_ratio = atr_current / atr_median if atr_median > 0 else 1.0
                        
                        # Get current session
                        session = self.session_manager.get_current_session()
                        
                        # Compute dynamic threshold
                        dynamic_threshold = self.threshold_manager.compute_threshold(
                            symbol=symbol_norm,
                            session=session,
                            atr_ratio=atr_ratio
                        )
                        
                        base_confluence = m1_data.get('microstructure_confluence', {}).get('score', 0)
                        if base_confluence < dynamic_threshold:
                            logger.debug(
                                f"Plan {plan.plan_id}: Fallback threshold check failed - "
                                f"Confluence {base_confluence:.1f} < Dynamic Threshold {dynamic_threshold:.1f} "
                                f"(ATR: {atr_ratio:.2f}x, Session: {session})"
                            )
                            return False
                        else:
                            logger.info(
                                f"Plan {plan.plan_id}: Fallback dynamic threshold passed - "
                                f"Confluence {base_confluence:.1f} >= Threshold {dynamic_threshold:.1f} "
                                f"(ATR: {atr_ratio:.2f}x, Session: {session})"
                            )
                    except Exception as e:
                        logger.warning(f"Error computing fallback dynamic threshold: {e}")
                        # Continue to next fallback
                        pass
                
                # Final fallback: Session-adjusted threshold if threshold_manager not available
                if self.session_manager:
                    try:
                        session_profile = self.session_manager.get_session_profile(session=current_session, symbol=symbol_norm)
                        session_bias = session_profile.get('session_bias_factor', 1.0)
                        adjusted_threshold = threshold * session_bias
                        base_confluence = m1_data.get('microstructure_confluence', {}).get('score', 0)
                        if base_confluence < adjusted_threshold:
                            logger.debug(
                                f"Plan {plan.plan_id}: Confluence {base_confluence:.1f} < session-adjusted threshold {adjusted_threshold:.1f} "
                                f"(Session: {current_session}, Bias: {session_bias:.2f})"
                            )
                            return False
                    except:
                        pass  # Fallback to default threshold
            
            # Log M1 context (Phase 2.1.1)
            choch_bos = m1_data.get('choch_bos', {})
            base_confluence = m1_data.get('microstructure_confluence', {}).get('score', 0)
            logger.info(
                f"M1 validation passed for {plan.plan_id}: "
                f"CHOCH={choch_bos.get('has_choch', False)}, "
                f"BOS={choch_bos.get('has_bos', False)}, "
                f"Confidence={confidence:.1f}, "
                f"Confluence={base_confluence:.1f}, "
                f"Session={current_session}"
            )
            
            return True
            
        except Exception as e:
            logger.warning(f"Error in M1 validation for plan {plan.plan_id}: {e}")
            return True  # Don't block execution on M1 validation errors
    
    def _check_m1_conditions(self, plan: TradePlan, m1_data: Dict[str, Any]) -> bool:
        """
        Check M1-specific conditions from plan.
        
        Args:
            plan: Trade plan
            m1_data: M1 microstructure analysis data
            
        Returns:
            True if all M1 conditions are met
        """
        conditions = plan.conditions
        choch_bos = m1_data.get('choch_bos', {})
        
        # M1 CHOCH condition
        if conditions.get('m1_choch', False):
            has_choch = choch_bos.get('has_choch', False)
            choch_confirmed = choch_bos.get('choch_confirmed', False)
            if not (has_choch and choch_confirmed):
                logger.debug(f"M1 CHOCH condition not met: has_choch={has_choch}, confirmed={choch_confirmed}")
                return False
        
        # M1 BOS condition
        if conditions.get('m1_bos', False):
            has_bos = choch_bos.get('has_bos', False)
            if not has_bos:
                logger.debug(f"M1 BOS condition not met")
                return False
        
        # M1 CHOCH + BOS combo
        if conditions.get('m1_choch_bos_combo', False):
            choch_bos_combo = choch_bos.get('choch_bos_combo', False)
            if not choch_bos_combo:
                logger.debug(f"M1 CHOCH+BOS combo condition not met")
                return False
        
        # M1 Volatility conditions
        volatility = m1_data.get('volatility', {})
        if conditions.get('m1_volatility_contracting', False):
            if volatility.get('state') != 'CONTRACTING':
                return False
        
        if conditions.get('m1_volatility_expanding', False):
            if volatility.get('state') != 'EXPANDING':
                return False
        
        if 'm1_squeeze_duration' in conditions:
            squeeze_duration = volatility.get('squeeze_duration', 0)
            if squeeze_duration < conditions['m1_squeeze_duration']:
                return False
        
        # M1 Momentum quality
        if 'm1_momentum_quality' in conditions:
            required_quality = conditions['m1_momentum_quality']
            momentum = m1_data.get('momentum', {})
            actual_quality = momentum.get('quality', 'CHOPPY')
            quality_hierarchy = {'CHOPPY': 0, 'FAIR': 1, 'GOOD': 2, 'EXCELLENT': 3}
            if quality_hierarchy.get(actual_quality, 0) < quality_hierarchy.get(required_quality, 0):
                return False
        
        # M1 Structure type
        if 'm1_structure_type' in conditions:
            structure = m1_data.get('structure', {})
            if structure.get('type') != conditions['m1_structure_type']:
                return False
        
        # M1 Trend alignment
        if 'm1_trend_alignment' in conditions:
            trend_context = m1_data.get('trend_context', {})
            alignment = trend_context.get('alignment', 'WEAK')
            required_alignment = conditions['m1_trend_alignment']
            alignment_hierarchy = {'WEAK': 0, 'MODERATE': 1, 'STRONG': 2}
            if alignment_hierarchy.get(alignment, 0) < alignment_hierarchy.get(required_alignment, 0):
                return False
        
        # M1 Signal summary
        if 'm1_signal_summary' in conditions:
            required_signal = conditions['m1_signal_summary']
            actual_signal = m1_data.get('signal_summary', 'NEUTRAL')
            if actual_signal != required_signal:
                return False
        
        # M1 Rejection wick condition
        if 'm1_rejection_wick' in conditions and conditions['m1_rejection_wick']:
            rejection_wicks = m1_data.get('rejection_wicks', [])
            if not rejection_wicks:
                return False
            # Check if any rejection wick is near entry price
            tolerance = plan.conditions.get('tolerance')
            if tolerance is None:
                from infra.tolerance_helper import get_price_tolerance
                tolerance = get_price_tolerance(plan.symbol)
            # Check if any wick is near entry
            near_entry = any(
                abs(wick.get('price', 0) - plan.entry_price) <= tolerance
                for wick in rejection_wicks
            )
            if not near_entry:
                return False
        
        # M1 Order block condition
        if 'm1_order_block' in conditions and conditions['m1_order_block']:
            order_blocks = m1_data.get('order_blocks', [])
            if not order_blocks:
                return False
            # Check if any order block contains entry price
            tolerance = plan.conditions.get('tolerance')
            if tolerance is None:
                from infra.tolerance_helper import get_price_tolerance
                tolerance = get_price_tolerance(plan.symbol)
            # Check if entry price is within any order block range
            in_order_block = False
            for ob in order_blocks:
                price_range = ob.get('price_range', [])
                if len(price_range) == 2:
                    block_low = min(price_range)
                    block_high = max(price_range)
                    if block_low - tolerance <= plan.entry_price <= block_high + tolerance:
                        in_order_block = True
                        break
            if not in_order_block:
                return False
        
        return True
    
    def _calculate_m1_confidence(
        self,
        m1_data: Dict[str, Any],
        symbol: str,
        use_rolling_mean: bool = False
    ) -> float:
        """
        Calculate M1 confidence score using linear + sigmoid weighting.
        
        Args:
            m1_data: M1 microstructure analysis data
            symbol: Symbol name (for symbol-specific threshold)
            use_rolling_mean: Whether to use rolling mean over last 5 signals
            
        Returns:
            Confidence score (0-100)
        """
        try:
            choch_bos = m1_data.get('choch_bos', {})
            volatility = m1_data.get('volatility', {})
            rejection_wicks = m1_data.get('rejection_wicks', [])
            
            # Component scores
            choch_conf = choch_bos.get('confidence', 0)
            volatility_state = volatility.get('state', 'STABLE')
            volatility_conf = {
                'EXPANDING': 90,
                'CONTRACTING': 60,
                'STABLE': 70
            }.get(volatility_state, 70)
            
            # Rejection wick confidence (average of all wicks)
            rejection_conf = 0
            if rejection_wicks:
                wick_confidences = []
                for wick in rejection_wicks:
                    wick_ratio = wick.get('wick_ratio', 0)
                    body_ratio = wick.get('body_ratio', 0)
                    # Higher wick ratio = higher confidence
                    wick_score = min(100, wick_ratio * 30)  # Scale wick ratio to 0-100
                    # Lower body ratio = higher confidence (more rejection)
                    body_penalty = body_ratio * 20  # Penalize large bodies
                    wick_conf = max(0, wick_score - body_penalty)
                    wick_confidences.append(wick_conf)
                rejection_conf = sum(wick_confidences) / len(wick_confidences) if wick_confidences else 0
            else:
                rejection_conf = 50  # Neutral if no rejection wicks
            
            # Linear weighting (base)
            linear_confidence = (
                0.5 * choch_conf +
                0.3 * volatility_conf +
                0.2 * rejection_conf
            )
            
            # Get symbol-specific threshold
            threshold = 60  # Default (reduced from 70%)
            if self.asset_profiles:
                threshold = self.asset_profiles.get_confluence_minimum(symbol)
            
            # Sigmoid scaling (smooths threshold transition)
            confidence = self._sigmoid_scaling(
                linear_confidence,
                threshold=threshold,
                steepness=0.1
            )
            
            # Debug logging if enabled
            if self.config.get('choch_detection', {}).get('debug_confidence_weights', False):
                logger.debug(
                    f"Confidence weights for {symbol}: "
                    f"choch=0.5*{choch_conf:.1f}, vol=0.3*{volatility_conf:.1f}, "
                    f"rejection=0.2*{rejection_conf:.1f} → linear={linear_confidence:.1f} → "
                    f"sigmoid={confidence:.1f} (threshold={threshold})"
                )
            
            # Rolling mean (optional, smooths microstructure noise)
            if use_rolling_mean:
                if not hasattr(self, '_confidence_history'):
                    self._confidence_history = {}
                if symbol not in self._confidence_history:
                    self._confidence_history[symbol] = []
                
                self._confidence_history[symbol].append(confidence)
                # Keep only last 5
                if len(self._confidence_history[symbol]) > 5:
                    self._confidence_history[symbol] = self._confidence_history[symbol][-5:]
                
                # Return rolling mean
                return sum(self._confidence_history[symbol]) / len(self._confidence_history[symbol])
            
            return confidence
            
        except Exception as e:
            logger.warning(f"Error calculating M1 confidence: {e}")
            return 50  # Default neutral confidence
    
    def _sigmoid_scaling(self, value: float, threshold: float, steepness: float = 0.1) -> float:
        """
        Apply sigmoid scaling to smooth threshold transition.
        
        Args:
            value: Input value
            threshold: Threshold value
            steepness: Steepness parameter (lower = smoother)
            
        Returns:
            Scaled value
        """
        import math
        # Sigmoid function centered at threshold
        x = (value - threshold) / (threshold * steepness)
        sigmoid = 1 / (1 + math.exp(-x))
        # Scale to 0-100 range
        return threshold + (100 - threshold) * sigmoid
    
    def _validate_rejection_wick(self, plan: TradePlan, m1_data: Dict[str, Any], current_price: float) -> bool:
        """
        Validate rejection wick using M1 microstructure (filters fake dojis).
        
        Args:
            plan: Trade plan
            m1_data: M1 microstructure analysis
            current_price: Current price
            
        Returns:
            True if rejection wick is valid
        """
        try:
            rejection_wicks = m1_data.get('rejection_wicks', [])
            if not rejection_wicks:
                # No rejection wicks detected, skip validation
                return True
            
            # Check if any rejection wick is near entry price
            tolerance = plan.conditions.get('tolerance')
            if tolerance is None:
                from infra.tolerance_helper import get_price_tolerance
                tolerance = get_price_tolerance(plan.symbol)
            
            for wick in rejection_wicks:
                wick_price = wick.get('price', 0)
                wick_ratio = wick.get('wick_ratio', 0)
                body_ratio = wick.get('body_ratio', 0)
                
                # Check if wick is near entry price
                if abs(wick_price - plan.entry_price) <= tolerance:
                    # Validate wick quality (filter fake dojis)
                    # Good wick: high wick ratio, low body ratio
                    if wick_ratio >= 2.0 and body_ratio <= 0.5:
                        logger.debug(f"Valid rejection wick detected at {wick_price}")
                        return True
            
            # If plan requires rejection wick but none found near entry
            if plan.conditions.get('m1_rejection_wick', False):
                logger.debug(f"No valid rejection wick near entry price {plan.entry_price}")
                return False
            
            return True
            
        except Exception as e:
            logger.warning(f"Error validating rejection wick: {e}")
            return True  # Don't block on validation errors
    
    def _detect_liquidity_sweep(self, plan: TradePlan, m1_data: Dict[str, Any], current_price: float) -> bool:
        """
        Detect liquidity sweep using M1 liquidity zones.
        
        Args:
            plan: Trade plan
            m1_data: M1 microstructure analysis
            current_price: Current price
            
        Returns:
            True if liquidity sweep detected (can improve stop-loss placement)
        """
        try:
            liquidity_zones = m1_data.get('liquidity_zones', [])
            liquidity_state = m1_data.get('liquidity_state', 'AWAY')
            
            # Check if price is near a liquidity zone (potential sweep)
            tolerance = plan.conditions.get('tolerance')
            if tolerance is None:
                from infra.tolerance_helper import get_price_tolerance
                tolerance = get_price_tolerance(plan.symbol)
            
            for zone in liquidity_zones:
                zone_price = zone.get('price', 0)
                zone_type = zone.get('type', '')
                
                # Check if price swept through zone
                if abs(current_price - zone_price) <= tolerance:
                    # Sweep detected - can use tighter stop-loss
                    logger.info(
                        f"Liquidity sweep detected at {zone_type} {zone_price} for {plan.plan_id}. "
                        f"Consider tighter stop-loss (1.5-2 ATR sharper)"
                    )
                    return True
            
            return False
            
        except Exception as e:
            logger.warning(f"Error detecting liquidity sweep: {e}")
            return False
    
    def _validate_vwap_microstructure_combo(self, plan: TradePlan, m1_data: Dict[str, Any]) -> bool:
        """
        Validate VWAP + Microstructure combo for enhanced signal confirmation.
        
        Args:
            plan: Trade plan
            m1_data: M1 microstructure analysis
            
        Returns:
            True if VWAP and microstructure align
        """
        try:
            # Get VWAP state from M1 data (if available)
            # Note: VWAP calculation should be done in M1 analyzer
            signal_summary = m1_data.get('signal_summary', 'NEUTRAL')
            structure = m1_data.get('structure', {})
            structure_type = structure.get('type', 'CHOPPY')
            
            # Check if plan direction aligns with microstructure
            if plan.direction == "BUY":
                # Bullish microstructure expected
                if signal_summary != "BULLISH_MICROSTRUCTURE":
                    logger.debug(f"VWAP/Microstructure mismatch: BUY plan but signal is {signal_summary}")
                    return False
                # Structure should be bullish
                if structure_type not in ['HIGHER_HIGH', 'HIGHER_LOW']:
                    logger.debug(f"Structure not bullish: {structure_type}")
                    return False
            elif plan.direction == "SELL":
                # Bearish microstructure expected
                if signal_summary != "BEARISH_MICROSTRUCTURE":
                    logger.debug(f"VWAP/Microstructure mismatch: SELL plan but signal is {signal_summary}")
                    return False
                # Structure should be bearish
                if structure_type not in ['LOWER_LOW', 'LOWER_HIGH']:
                    logger.debug(f"Structure not bearish: {structure_type}")
                    return False
            
            logger.debug(f"VWAP/Microstructure combo validated for {plan.plan_id}")
            return True
            
        except Exception as e:
            logger.warning(f"Error validating VWAP/Microstructure combo: {e}")
            return True  # Don't block on validation errors
    
    def _batch_refresh_m1_data(self):
        """
        Batch refresh M1 data for all active symbols in parallel (Phase 2.1.1).
        
        Performance optimization: Uses asyncio.gather() for parallel refresh.
        """
        if not self.m1_refresh_manager or not self.m1_data_fetcher:
            return
        
        try:
            # Get all unique symbols from pending plans
            active_symbols = set()
            for plan in self.plans.values():
                if plan.status == "pending" and plan.symbol:
                    symbol_base = plan.symbol.upper().rstrip('Cc')
                    symbol_norm = symbol_base + 'c'
                    active_symbols.add(symbol_norm)
            
            if not active_symbols:
                return
            
            # Check which symbols need refresh
            symbols_to_refresh = []
            for symbol in active_symbols:
                # Check cache first
                cache_age = time.time() - self._m1_cache_timestamps.get(symbol, 0)
                cache_duration = self.config.get('m1_integration', {}).get('cache_duration_seconds', 30)
                
                # Refresh if cache expired or data is stale
                if cache_age > cache_duration or self.m1_refresh_manager.check_and_refresh_stale(symbol, max_age_seconds=180):
                    symbols_to_refresh.append(symbol)
            
            # Batch refresh in parallel
            if symbols_to_refresh:
                import asyncio
                try:
                    asyncio.run(self.m1_refresh_manager.refresh_symbols_batch(symbols_to_refresh))
                    logger.debug(f"Batch refreshed M1 data for {len(symbols_to_refresh)} symbols")
                except Exception as e:
                    logger.warning(f"Error in batch refresh: {e}")
        
        except Exception as e:
            logger.warning(f"Error in batch M1 refresh: {e}")
    
    def _is_m1_signal_stale(self, plan: TradePlan) -> bool:
        """
        Check if M1 signal is stale for a plan (Phase 2.1.1).
        
        Args:
            plan: Trade plan to check
            
        Returns:
            True if signal is stale, False otherwise
        """
        if not self.m1_analyzer or not plan.symbol:
            return False
        
        try:
            # Get cached M1 data or fetch fresh
            symbol_base = plan.symbol.upper().rstrip('Cc')
            symbol_norm = symbol_base + 'c'
            
            # Check cache
            cache_age = time.time() - self._m1_cache_timestamps.get(symbol_norm, 0)
            cache_duration = self.config.get('m1_integration', {}).get('cache_duration_seconds', 30)
            
            if symbol_norm in self._m1_data_cache and cache_age < cache_duration:
                m1_data = self._m1_data_cache[symbol_norm]['data']
            else:
                # Fetch fresh data
                if not self.m1_data_fetcher:
                    return False
                
                m1_candles = self.m1_data_fetcher.fetch_m1_data(symbol_norm, count=200)
                if not m1_candles or len(m1_candles) < 50:
                    return False
                
                m1_data = self.m1_analyzer.analyze_microstructure(
                    symbol=symbol_norm,
                    candles=m1_candles
                )
                
                # Update cache
                self._m1_data_cache[symbol_norm] = {
                    'data': m1_data,
                    'timestamp': time.time(),
                    'last_signal_timestamp': m1_data.get('last_signal_timestamp') if m1_data else None
                }
                self._m1_cache_timestamps[symbol_norm] = time.time()
            
            if not m1_data or not m1_data.get('available'):
                return False
            
            # Check signal age
            signal_age = m1_data.get('signal_age_seconds', 0)
            stale_threshold = self.config.get('m1_integration', {}).get('signal_stale_threshold_seconds', 300)
            
            if signal_age > stale_threshold:
                logger.debug(
                    f"Plan {plan.plan_id}: M1 signal is stale "
                    f"(age: {signal_age:.0f}s > threshold: {stale_threshold}s)"
                )
                return True
            
            return False
            
        except Exception as e:
            logger.warning(f"Error checking M1 signal staleness: {e}")
            return False
    
    def _get_cached_m1_data(self, symbol: str) -> Optional[Dict[str, Any]]:
        """
        Get cached M1 data if available and fresh (Phase 2.1.1).
        
        Args:
            symbol: Symbol name
            
        Returns:
            Cached M1 data or None if not available/fresh
        """
        symbol_base = symbol.upper().rstrip('Cc')
        symbol_norm = symbol_base + 'c'
        
        if symbol_norm not in self._m1_data_cache:
            return None
        
        cache_age = time.time() - self._m1_cache_timestamps.get(symbol_norm, 0)
        cache_duration = self.config.get('m1_integration', {}).get('cache_duration_seconds', 30)
        
        if cache_age > cache_duration:
            # Cache expired
            if symbol_norm in self._m1_data_cache:
                del self._m1_data_cache[symbol_norm]
            if symbol_norm in self._m1_cache_timestamps:
                del self._m1_cache_timestamps[symbol_norm]
            return None
        
        return self._m1_data_cache[symbol_norm]['data']
    
    def _cache_m1_data(self, symbol: str, m1_data: Dict[str, Any]):
        """
        Cache M1 data for performance optimization (Phase 2.1.1).
        
        Args:
            symbol: Symbol name
            m1_data: M1 analysis data
        """
        symbol_base = symbol.upper().rstrip('Cc')
        symbol_norm = symbol_base + 'c'
        
        # Track signal timestamp for change detection
        last_signal_ts = m1_data.get('last_signal_timestamp') if m1_data else None
        if last_signal_ts:
            self._last_signal_timestamps[symbol_norm] = last_signal_ts
        
        self._m1_data_cache[symbol_norm] = {
            'data': m1_data,
            'timestamp': time.time(),
            'last_signal_timestamp': last_signal_ts
        }
        self._m1_cache_timestamps[symbol_norm] = time.time()
    
    def _has_m1_signal_changed(self, plan: TradePlan) -> bool:
        """
        Detect if M1 signal has changed since last check (Phase 2.1.1).
        
        Args:
            plan: Trade plan to check
            
        Returns:
            True if signal changed, False otherwise
        """
        if not self.m1_analyzer or not plan.symbol:
            return False
        
        try:
            symbol_base = plan.symbol.upper().rstrip('Cc')
            symbol_norm = symbol_base + 'c'
            
            # Get current M1 data
            m1_data = self._get_cached_m1_data(symbol_norm)
            if not m1_data:
                return False  # No data to compare
            
            current_signal_ts = m1_data.get('last_signal_timestamp')
            if not current_signal_ts:
                return False
            
            # Compare with last known signal timestamp
            last_known_ts = self._last_signal_timestamps.get(symbol_norm)
            
            if last_known_ts is None:
                # First time seeing this signal
                self._last_signal_timestamps[symbol_norm] = current_signal_ts
                return False
            
            # Signal changed if timestamp is different
            if current_signal_ts != last_known_ts:
                self._last_signal_timestamps[symbol_norm] = current_signal_ts
                return True
            
            return False
            
        except Exception as e:
            logger.warning(f"Error detecting M1 signal change: {e}")
            return False
    
    def _execute_trade(self, plan: TradePlan) -> bool:
        """Execute a trade plan using MT5Service"""
        try:
            # Check if this is part of a bracket trade - cancel the other side
            bracket_id = plan.conditions.get("bracket_trade_id")
            if bracket_id:
                self._cancel_bracket_other_side(bracket_id, plan.plan_id)
            
            # Ensure MT5 is connected
            if not self.mt5_service.connect():
                logger.error("Failed to connect to MT5")
                return False
                
            # Normalize symbol (MT5Service will handle symbol validation)
            symbol_base = plan.symbol.upper().rstrip('Cc')
            if not plan.symbol.upper().endswith('C'):
                symbol_norm = symbol_base + 'c'  # lowercase 'c' for MT5
            else:
                symbol_norm = symbol_base + 'c'  # always use lowercase 'c'
            
            # Try symbol variations if first attempt fails (case sensitivity)
            symbol_variations = [
                symbol_norm,           # BTCUSDc (preferred)
                symbol_base + 'C',     # BTCUSDC (uppercase variant)
                plan.symbol.upper(),   # Original uppercased
                plan.symbol,           # Original as-is
            ]
            
            # Find valid symbol
            symbol_norm_actual = None
            for sym_var in symbol_variations:
                try:
                    # Try to get quote - if it works, symbol is valid
                    quote = self.mt5_service.get_quote(sym_var)
                    symbol_norm_actual = sym_var
                    if sym_var != symbol_variations[0]:
                        logger.debug(f"Symbol found as '{sym_var}' instead of '{symbol_variations[0]}'")
                    break
                except Exception:
                    continue
            
            if symbol_norm_actual is None:
                logger.error(
                    f"Symbol '{plan.symbol}' not found in MT5 after trying variations: {symbol_variations}"
                )
                return False
            
            # Use the actual symbol name that worked
            symbol_norm = symbol_norm_actual
                
            # Calculate lot size - always default to 0.01 if volume is 0 or None
            lot_size = plan.volume if plan.volume and plan.volume > 0 else 0.01
            if lot_size != plan.volume:
                logger.info(f"Plan {plan.plan_id} had volume {plan.volume}, using default 0.01")
                
            # Determine direction
            direction = "BUY" if plan.direction.upper() == "BUY" else "SELL"
            
            # Sanitize comment for MT5 (MT5Service will use "market" for market orders anyway, but sanitize to be safe)
            from infra.mt5_service import sanitize_mt5_comment
            comment_base = f"Auto executed plan {plan.plan_id}"
            safe_comment = sanitize_mt5_comment(comment_base)
            
            # Execute trade using MT5Service (handles all validation, fresh prices, proper filling mode)
            result = self.mt5_service.open_order(
                symbol=symbol_norm,
                side=direction,
                lot=lot_size,
                sl=plan.stop_loss,
                tp=plan.take_profit,
                comment=safe_comment,
            )
            
            # Check result
            if not result.get("ok"):
                error_msg = result.get("message", "Unknown error")
                retcode = result.get("details", {}).get("retcode", "unknown")
                logger.error(
                    f"Trade execution failed for plan {plan.plan_id}: "
                    f"retcode={retcode}, message={error_msg}"
                )
                return False
                
            # Get ticket from result
            ticket = result.get("details", {}).get("ticket")
            if not ticket:
                logger.error(f"Trade executed but no ticket returned for plan {plan.plan_id}")
                return False
            
            # Verify SL/TP were actually set after execution
            result_details = result.get("details", {})
            final_sl = result_details.get("final_sl")
            final_tp = result_details.get("final_tp")
            price_executed = result_details.get("price_executed", plan.entry_price)
            
            # Log result details for debugging
            logger.info(f"SL/TP Verification for ticket {ticket}: final_sl={final_sl}, final_tp={final_tp}, price_executed={price_executed}")
            logger.debug(f"Result details keys: {list(result_details.keys())}")
            
            # Also check position directly from MT5 to verify SL/TP
            actual_sl = None
            actual_tp = None
            try:
                import MetaTrader5 as mt5
                if self.mt5_service.connect():
                    positions = mt5.positions_get(ticket=ticket)
                    if positions and len(positions) > 0:
                        pos = positions[0]
                        actual_sl = float(getattr(pos, "sl", 0.0) or 0.0)
                        actual_tp = float(getattr(pos, "tp", 0.0) or 0.0)
                        logger.info(f"Position check for ticket {ticket}: actual_sl={actual_sl}, actual_tp={actual_tp}")
                        
                        # Use actual position values if result details don't have them
                        if final_sl is None and actual_sl > 0:
                            final_sl = actual_sl
                        if final_tp is None and actual_tp > 0:
                            final_tp = actual_tp
            except Exception as e:
                logger.debug(f"Could not check position directly from MT5: {e}")
            
            sl_missing = False
            tp_missing = False
            
            # Check if SL/TP are missing (None or 0)
            if final_sl is None or final_sl == 0:
                sl_missing = True
                logger.warning(f"⚠️ SL NOT SET for ticket {ticket} (plan {plan.plan_id}) - final_sl={final_sl}, actual_sl={actual_sl}")
            
            if final_tp is None or final_tp == 0:
                tp_missing = True
                logger.warning(f"⚠️ TP NOT SET for ticket {ticket} (plan {plan.plan_id}) - final_tp={final_tp}, actual_tp={actual_tp}")
            
            # If SL or TP are missing, send Discord alert
            if sl_missing or tp_missing:
                logger.warning(f"⚠️ SL/TP MISSING - Sending Discord alert for ticket {ticket}")
                try:
                    from discord_notifications import DiscordNotifier
                    discord_notifier = DiscordNotifier()
                    logger.info(f"Discord notifier initialized: enabled={discord_notifier.enabled}")
                    if discord_notifier.enabled:
                        alert_message = f"""🚨 **CRITICAL: SL/TP NOT SET AFTER EXECUTION**

📊 **Plan ID**: {plan.plan_id}
💱 **Symbol**: {plan.symbol}
📈 **Direction**: {plan.direction}
🎫 **Ticket**: {ticket}
💰 **Entry**: {price_executed}
🛡️ **Planned SL**: {plan.stop_loss}
🎯 **Planned TP**: {plan.take_profit}

❌ **Status**:
{'❌ Stop Loss NOT SET' if sl_missing else '✅ Stop Loss: ' + str(final_sl)}
{'❌ Take Profit NOT SET' if tp_missing else '✅ Take Profit: ' + str(final_tp)}

⚠️ **Action Required**: Please manually set SL/TP in MT5 immediately!

⏰ **Time**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"""
                        
                        # Use error alert for critical issues (red color)
                        success = discord_notifier.send_error_alert(
                            error_message=alert_message,
                            component="Auto Execution System"
                        )
                        if success:
                            logger.info(f"✅ Discord alert sent successfully for missing SL/TP on ticket {ticket}")
                        else:
                            logger.error(f"❌ Failed to send Discord alert for missing SL/TP on ticket {ticket}")
                    else:
                        logger.error(f"❌ Discord notifier is not enabled - cannot send alert for ticket {ticket}")
                except Exception as e:
                    logger.error(f"❌ Error sending Discord alert for missing SL/TP: {e}", exc_info=True)
                
            # Update plan status
            plan.status = "executed"
            plan.executed_at = datetime.now().isoformat()
            plan.ticket = ticket
            
            # Update database
            with sqlite3.connect(self.db_path) as conn:
                conn.execute("""
                    UPDATE trade_plans 
                    SET status = 'executed', executed_at = ?, ticket = ?
                    WHERE plan_id = ?
                """, (plan.executed_at, plan.ticket, plan.plan_id))
            
            # Auto-register to DTMS (one-liner wrapper)
            try:
                from dtms_integration import auto_register_dtms
                # Get executed price from result details
                executed_price = result.get("details", {}).get("price_executed") or result.get("details", {}).get("price_requested", 0.0)
                result_dict = {
                    'symbol': symbol_norm,
                    'direction': direction,
                    'entry_price': executed_price,
                    'volume': lot_size,
                    'stop_loss': plan.stop_loss,
                    'take_profit': plan.take_profit
                }
                auto_register_dtms(ticket, result_dict)
            except Exception:
                pass  # Silent failure
            
            # M1 Context in Execution Logs (Phase 2.1.1)
            m1_data = None
            if self.m1_analyzer and plan.symbol:
                try:
                    symbol_base = plan.symbol.upper().rstrip('Cc')
                    symbol_norm = symbol_base + 'c'
                    
                    # Get cached M1 data or fetch fresh
                    m1_data = self._get_cached_m1_data(symbol_norm)
                    if not m1_data and self.m1_data_fetcher:
                        m1_candles = self.m1_data_fetcher.fetch_m1_data(symbol_norm, count=200)
                        if m1_candles and len(m1_candles) >= 50:
                            m1_data = self.m1_analyzer.analyze_microstructure(
                                symbol=symbol_norm,
                                candles=m1_candles
                            )
                    
                    if m1_data and m1_data.get('available'):
                        confidence = self._calculate_m1_confidence(m1_data, symbol_norm)
                        logger.info(
                            f"M1 context for {plan.plan_id}: "
                            f"Signal={m1_data.get('signal_summary', 'N/A')}, "
                            f"CHOCH={m1_data.get('choch_bos', {}).get('has_choch', False)}, "
                            f"Volatility={m1_data.get('volatility', {}).get('state', 'N/A')}, "
                            f"Confidence={confidence:.1f}%"
                        )
                except Exception as e:
                    logger.debug(f"Error logging M1 context: {e}")
            
            # Real-Time Signal Learning: Store signal outcome (Phase 2.2)
            if self.signal_learner and plan.status == 'executed' and m1_data:
                try:
                    symbol_base = plan.symbol.upper().rstrip('Cc')
                    symbol_norm = symbol_base + 'c'
                    
                    # Get session from M1 data or session manager
                    session = m1_data.get('session_context', {}).get('session', 'UNKNOWN')
                    if not session or session == 'UNKNOWN':
                        if self.session_manager:
                            session = self.session_manager.get_current_session()
                    
                    # Get signal detection timestamp
                    signal_detection_timestamp = m1_data.get('signal_detection_timestamp') or m1_data.get('last_signal_timestamp')
                    execution_timestamp = datetime.now(timezone.utc)
                    
                    # Get base confluence
                    base_confluence = m1_data.get('microstructure_confluence', {}).get('base_score') or \
                                    m1_data.get('microstructure_confluence', {}).get('score', 0)
                    
                    # Calculate R:R achieved (if we have P&L data)
                    rr_achieved = None
                    if hasattr(plan, 'pnl') and plan.pnl is not None and plan.stop_loss:
                        risk = abs(plan.entry_price - plan.stop_loss)
                        if risk > 0:
                            rr_achieved = plan.pnl / risk
                    
                    # Determine signal outcome (will be updated when trade closes)
                    # For now, mark as executed
                    signal_outcome = "NO_TRADE"  # Will be updated to WIN/LOSS when trade closes
                    
                    # Store signal outcome
                    event_id = self.signal_learner.store_signal_outcome(
                        symbol=symbol_norm,
                        session=session,
                        confluence=base_confluence,
                        signal_outcome=signal_outcome,
                        event_type="CHOCH",  # Default, could be enhanced to detect BOS/CHOCH_BOS_COMBO
                        rr_achieved=rr_achieved,
                        signal_detection_timestamp=signal_detection_timestamp,
                        execution_timestamp=execution_timestamp,
                        base_confluence=base_confluence,
                        volatility_state=m1_data.get('volatility', {}).get('state'),
                        strategy_hint=m1_data.get('strategy_hint'),
                        initial_confidence=m1_data.get('choch_bos', {}).get('confidence'),
                        executed=True,
                        trade_id=str(plan.ticket) if plan.ticket else None
                    )
                    
                    logger.debug(f"Stored signal outcome for {plan.plan_id}: event_id={event_id}")
                    
                except Exception as e:
                    logger.warning(f"Error storing signal outcome: {e}", exc_info=True)
            
            # Send Discord notification
            self._send_discord_notification(plan, result)
            
            logger.info(f"Successfully executed trade plan {plan.plan_id}, ticket: {plan.ticket}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to execute trade plan {plan.plan_id}: {e}")
            return False
    
    def _send_discord_notification(self, plan: TradePlan, result):
        """Send Discord notification about executed trade"""
        try:
            from discord_notifications import DiscordNotifier
            
            discord_notifier = DiscordNotifier()
            if not discord_notifier.enabled:
                logger.warning("Discord notifications not enabled, skipping notification")
                return
                
            message = f"""🤖 **Auto-Executed Trade Plan**

📊 **Plan ID**: {plan.plan_id}
💱 **Symbol**: {plan.symbol}
📈 **Direction**: {plan.direction}
💰 **Entry**: {plan.entry_price}
🛡️ **SL**: {plan.stop_loss}
🎯 **TP**: {plan.take_profit}
📦 **Volume**: {plan.volume}
🎫 **Ticket**: {plan.ticket}

⏰ **Executed**: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
📝 **Notes**: {plan.notes or 'Auto-executed by system'}

✅ **Trade successfully executed!**"""
            
            success = discord_notifier.send_system_alert("AUTO_EXECUTION", message)
            if success:
                logger.info("Discord notification sent successfully")
            else:
                logger.error("Failed to send Discord notification")
                
        except Exception as e:
            logger.error(f"Error sending Discord notification: {e}")
    
    def _monitor_loop(self):
        """Main monitoring loop with M1 integration (Phase 2.1.1)"""
        logger.info("Auto execution system started")
        
        while self.running:
            try:
                # Performance Optimization: Batch refresh M1 data for all active symbols (Phase 2.1.1)
                if self.config.get('m1_integration', {}).get('batch_refresh', True):
                    self._batch_refresh_m1_data()
                
                # Check each pending plan
                for plan_id, plan in list(self.plans.items()):
                    if plan.status != "pending":
                        continue
                        
                    # Check if plan has expired
                    if plan.expires_at and datetime.fromisoformat(plan.expires_at) < datetime.now():
                        plan.status = "expired"
                        del self.plans[plan_id]
                        continue
                    
                    # Real-Time M1 Update Detection: Check signal staleness and changes (Phase 2.1.1)
                    if self._is_m1_signal_stale(plan):
                        logger.debug(f"Plan {plan_id}: M1 signal is stale, skipping check")
                        continue
                    
                    # Detect signal changes and re-evaluate if needed
                    if self._has_m1_signal_changed(plan):
                        logger.info(f"Plan {plan_id}: M1 signal changed, re-evaluating conditions")
                        # Signal changed - continue to check conditions
                    
                    # Refresh M1 data if needed (Phase 2.1.1)
                    if self.config.get('m1_integration', {}).get('refresh_before_check', True):
                        if self.m1_refresh_manager and plan.symbol:
                            symbol_base = plan.symbol.upper().rstrip('Cc')
                            symbol_norm = symbol_base + 'c'
                            stale_threshold = self.config.get('m1_integration', {}).get('stale_threshold_seconds', 180)
                            self.m1_refresh_manager.check_and_refresh_stale(symbol_norm, max_age_seconds=stale_threshold)
                    
                    # Check conditions
                    if self._check_conditions(plan):
                        logger.info(f"Conditions met for plan {plan_id}, executing trade")
                        if self._execute_trade(plan):
                            del self.plans[plan_id]
                        else:
                            logger.error(f"Failed to execute plan {plan_id}")
                
                # Sleep before next check
                time.sleep(self.check_interval)
                
            except Exception as e:
                logger.error(f"Error in monitoring loop: {e}")
                time.sleep(self.check_interval)
    
    def start(self):
        """Start the auto execution system"""
        if self.running:
            logger.warning("Auto execution system already running")
            return
            
        self.running = True
        self.monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self.monitor_thread.start()
        logger.info("Auto execution system started")
    
    def stop(self):
        """Stop the auto execution system"""
        self.running = False
        if self.monitor_thread:
            self.monitor_thread.join()
        logger.info("Auto execution system stopped")
    
    def get_status(self) -> Dict[str, Any]:
        """Get system status"""
        # Reload plans from database to ensure we have all pending plans
        # This ensures plans created by other processes or after system initialization are included
        self.plans = self._load_plans()
        
        return {
            "running": self.running,
            "pending_plans": len(self.plans),
            "plans": [asdict(plan) for plan in self.plans.values()]
        }

# Global instance
auto_execution_system = None

def get_auto_execution_system() -> AutoExecutionSystem:
    """Get the global auto execution system instance"""
    global auto_execution_system
    if auto_execution_system is None:
        # Try to get M1 components if available
        m1_data_fetcher = None
        m1_analyzer = None
        session_manager = None
        asset_profiles = None
        
        try:
            from infra.m1_data_fetcher import M1DataFetcher
            from infra.m1_microstructure_analyzer import M1MicrostructureAnalyzer
            from infra.m1_session_volatility_profile import SessionVolatilityProfile
            from infra.m1_asset_profiles import AssetProfileManager
            from infra.m1_threshold_calibrator import SymbolThresholdManager
            from infra.mt5_service import MT5Service
            
            mt5_service = MT5Service()
            asset_profiles = AssetProfileManager("config/asset_profiles.json")
            session_manager = SessionVolatilityProfile(asset_profiles)
            threshold_manager = SymbolThresholdManager("config/threshold_profiles.json")
            
            m1_data_fetcher = M1DataFetcher(data_source=mt5_service, max_candles=200)
            m1_analyzer = M1MicrostructureAnalyzer(
                mt5_service=mt5_service,
                session_manager=session_manager,
                asset_profiles=asset_profiles,
                threshold_manager=threshold_manager
            )
        except Exception as e:
            # M1 components not available - log the error for debugging
            import logging
            logger = logging.getLogger(__name__)
            logger.warning(f"M1 components not available in get_auto_execution_system(): {e}")
            import traceback
            logger.debug(f"Traceback: {traceback.format_exc()}")
        
        auto_execution_system = AutoExecutionSystem(
            m1_analyzer=m1_analyzer,
            m1_data_fetcher=m1_data_fetcher,
            session_manager=session_manager,
            asset_profiles=asset_profiles
        )
    return auto_execution_system

def start_auto_execution_system():
    """Start the auto execution system"""
    system = get_auto_execution_system()
    system.start()

def stop_auto_execution_system():
    """Stop the auto execution system"""
    system = get_auto_execution_system()
    system.stop()
