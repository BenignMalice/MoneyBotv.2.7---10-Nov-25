"""
ChatGPT Auto Execution Integration
Allows ChatGPT to create trade plans that are monitored and executed automatically.
"""

import json
import uuid
import re
import logging
from datetime import datetime, timedelta
from typing import Dict, Any, Optional, Tuple, List
from auto_execution_system import get_auto_execution_system, TradePlan
from infra.tolerance_helper import get_price_tolerance

logger = logging.getLogger(__name__)

class ChatGPTAutoExecution:
    """Integration between ChatGPT and auto execution system"""
    
    def __init__(self):
        self.auto_system = get_auto_execution_system()
    
    def create_trade_plan(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        volume: float = 0.01,
        conditions: Dict[str, Any] = None,
        expires_hours: int = 24,
        notes: str = None
    ) -> Dict[str, Any]:
        """Create a trade plan for auto execution"""
        
        # Generate unique plan ID
        plan_id = f"chatgpt_{uuid.uuid4().hex[:8]}"
        
        # Set expiration time
        expires_at = (datetime.now() + timedelta(hours=expires_hours)).isoformat()
        
        # Ensure volume defaults to 0.01 if not specified or is 0
        if volume is None or volume == 0:
            volume = 0.01
            logger.info(f"Volume not specified or is 0, defaulting to 0.01 for plan {symbol}")
        
        # Validate and fix conditions
        if conditions:
            conditions, validation_errors = self._validate_and_fix_conditions(conditions, symbol, entry_price, notes)
            
            if validation_errors:
                error_msg = "Invalid conditions detected:\n" + "\n".join(f"  - {err}" for err in validation_errors)
                logger.error(f"Plan creation failed for {symbol}: {error_msg}")
                return {
                    "success": False,
                    "message": error_msg,
                    "plan_id": None
                }
        
        # If no conditions provided, add default price_near condition
        # This ensures plans can actually execute automatically
        if not conditions or len(conditions) == 0:
            # Auto-calculate tolerance based on symbol type
            tolerance = get_price_tolerance(symbol)
            
            conditions = {
                "price_near": entry_price,
                "tolerance": tolerance
            }
        
        # If conditions have price_near but no tolerance, add it
        if conditions and "price_near" in conditions and "tolerance" not in conditions:
            conditions["tolerance"] = get_price_tolerance(symbol)
        
        # If conditions include structure conditions (choch_bull, choch_bear, rejection_wick)
        # but no timeframe is specified, try to extract it from notes
        if conditions and (conditions.get("choch_bull") or conditions.get("choch_bear") or conditions.get("rejection_wick")):
            # Check if timeframe is already specified
            if not (conditions.get("timeframe") or conditions.get("structure_tf") or conditions.get("tf")):
                # Try to extract timeframe from notes
                timeframe = None
                if notes:
                    # Look for common timeframe patterns: M1, M5, M15, M30, H1, H4, D1
                    # Case insensitive, can be standalone or part of words like "M15 BOS"
                    tf_pattern = r'\b(M1|M5|M15|M30|H1|H4|D1)\b'
                    matches = re.findall(tf_pattern, notes.upper())
                    if matches:
                        timeframe = matches[-1]  # Use last match (most recent mention)
                        logger.info(f"Extracted timeframe '{timeframe}' from notes for plan {plan_id}")
                
                if timeframe:
                    conditions["timeframe"] = timeframe
                else:
                    # Default to M5 if no timeframe found
                    conditions["timeframe"] = "M5"
                    logger.warning(f"No timeframe specified for structure condition in plan {plan_id}, defaulting to M5")
        
        # Create trade plan
        plan = TradePlan(
            plan_id=plan_id,
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            volume=volume,
            conditions=conditions,
            created_at=datetime.now().isoformat(),
            created_by="chatgpt",
            status="pending",
            expires_at=expires_at,
            notes=notes
        )
        
        # Add to auto execution system
        success = self.auto_system.add_plan(plan)
        
        if success:
            return {
                "success": True,
                "plan_id": plan_id,
                "message": f"Trade plan created successfully. System will monitor conditions and execute automatically.",
                "plan_details": {
                    "symbol": symbol,
                    "direction": direction,
                    "entry_price": entry_price,
                    "stop_loss": stop_loss,
                    "take_profit": take_profit,
                    "volume": volume,
                    "conditions": conditions,
                    "expires_at": expires_at,
                    "notes": notes
                }
            }
        else:
            return {
                "success": False,
                "message": "Failed to create trade plan"
            }
    
    def _validate_and_fix_conditions(
        self,
        conditions: Dict[str, Any],
        symbol: str,
        entry_price: float,
        notes: Optional[str] = None
    ) -> Tuple[Dict[str, Any], List[str]]:
        """
        Validate and fix condition format.
        Returns: (fixed_conditions, list_of_errors)
        """
        errors = []
        fixed_conditions = conditions.copy()
        
        # Check for old trigger_type/trigger_value format
        if "trigger_type" in fixed_conditions or "trigger_value" in fixed_conditions:
            errors.append(
                "Invalid condition format: 'trigger_type'/'trigger_value' detected. "
                "Use direct conditions instead:\n"
                "  - For CHOCH: Use 'choch_bull': true or 'choch_bear': true\n"
                "  - For Rejection Wick: Use 'rejection_wick': true\n"
                "  - For Order Block: Use 'order_block': true\n"
                "Example: {'choch_bull': true, 'timeframe': 'M5', 'price_near': entry_price}"
            )
            return fixed_conditions, errors
        
        # Check for invalid condition names
        invalid_conditions = {
            "bos_bear": ("choch_bear", "Use 'choch_bear': true instead of 'bos_bear'"),
            "bos_bull": ("choch_bull", "Use 'choch_bull': true instead of 'bos_bull'"),
            "price_retests_ob_level": (None, "Invalid condition 'price_retests_ob_level'. Use 'order_block': true with 'price_near' instead"),
            "vwap_support_resistance": (None, "Invalid condition 'vwap_support_resistance'. Use 'vwap_deviation': true instead"),
            "momentum_continuation": (None, "Invalid condition 'momentum_continuation'. Use 'ema_slope': true with 'ema_slope_direction' instead"),
            "confluence": (None, "Invalid condition 'confluence'. For range scalping, use 'moneybot.create_range_scalp_plan' instead"),
            "range_scalp_confluence": (None, "Invalid condition 'range_scalp_confluence'. Use 'moneybot.create_range_scalp_plan' instead"),
            "structure_confirmation": (None, "Invalid condition 'structure_confirmation'. Use 'choch_bull': true or 'choch_bear': true instead"),
            "plan_type": (None, "Invalid condition 'plan_type'. This is not a valid condition"),
        }
        
        for invalid_key, (correct_key, error_msg) in invalid_conditions.items():
            if invalid_key in fixed_conditions:
                if correct_key:
                    # Auto-fix: replace with correct condition
                    fixed_conditions[correct_key] = fixed_conditions.pop(invalid_key)
                    logger.info(f"Auto-fixed condition: {invalid_key} -> {correct_key}")
                else:
                    # Remove invalid condition
                    fixed_conditions.pop(invalid_key)
                    errors.append(error_msg)
        
        # Check for ema_slope_direction without ema_slope
        if "ema_slope_direction" in fixed_conditions and "ema_slope" not in fixed_conditions:
            fixed_conditions["ema_slope"] = True
            logger.info("Auto-fixed: Added 'ema_slope': true (required when using 'ema_slope_direction')")
        
        # Check for invalid volatility_state values
        if "volatility_state" in fixed_conditions:
            vol_state = fixed_conditions["volatility_state"]
            if isinstance(vol_state, str):
                vol_upper = vol_state.upper()
                valid_states = ["EXPANDING", "CONTRACTING", "STABLE"]
                if vol_upper not in valid_states:
                    # Try to map common invalid values
                    if "EXPAND" in vol_upper or "STRONG" in vol_upper or "TREND" in vol_upper:
                        fixed_conditions["volatility_state"] = "EXPANDING"
                        logger.info(f"Auto-fixed volatility_state: '{vol_state}' -> 'EXPANDING'")
                    elif "CONTRACT" in vol_upper:
                        fixed_conditions["volatility_state"] = "CONTRACTING"
                        logger.info(f"Auto-fixed volatility_state: '{vol_state}' -> 'CONTRACTING'")
                    else:
                        errors.append(
                            f"Invalid volatility_state value: '{vol_state}'. "
                            f"Must be one of: {', '.join(valid_states)}"
                        )
        
        # Check for order_block without order_block_type
        if fixed_conditions.get("order_block") and "order_block_type" not in fixed_conditions:
            fixed_conditions["order_block_type"] = "auto"
            logger.info("Auto-fixed: Added 'order_block_type': 'auto' (required when using 'order_block')")
        
        # Check for structure conditions without timeframe
        structure_conditions = ["choch_bull", "choch_bear", "rejection_wick"]
        has_structure = any(fixed_conditions.get(c) for c in structure_conditions)
        if has_structure and "timeframe" not in fixed_conditions:
            # Try to extract from notes
            timeframe = None
            if notes:
                tf_pattern = r'\b(M1|M5|M15|M30|H1|H4|D1)\b'
                matches = re.findall(tf_pattern, notes.upper())
                if matches:
                    timeframe = matches[-1]
            
            if timeframe:
                fixed_conditions["timeframe"] = timeframe
                logger.info(f"Auto-fixed: Added 'timeframe': '{timeframe}' (extracted from notes)")
            else:
                errors.append(
                    "Structure conditions (choch_bull, choch_bear, rejection_wick) require 'timeframe'. "
                    "Add 'timeframe': 'M5' (or M1, M15, M30, H1, H4, D1)"
                )
        
        # Check for indicators (old format)
        if "indicators" in fixed_conditions:
            errors.append(
                "Invalid condition format: 'indicators' object detected. "
                "Use direct conditions instead:\n"
                "  - For RSI: Not yet supported as a condition\n"
                "  - For Volume: Not yet supported as a condition\n"
                "Remove 'indicators' and use structure/price conditions instead"
            )
        
        return fixed_conditions, errors
    
    def create_choch_plan(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        volume: float = 0.01,
        choch_type: str = "bear",  # "bear" or "bull"
        price_tolerance: Optional[float] = None,
        expires_hours: int = 24,
        notes: str = None
    ) -> Dict[str, Any]:
        """Create a CHOCH-based trade plan"""
        
        # Auto-calculate tolerance if not provided
        if price_tolerance is None:
            price_tolerance = get_price_tolerance(symbol)
        
        conditions = {
            f"choch_{choch_type}": True,
            "price_near": entry_price,
            "tolerance": price_tolerance
        }
        
        return self.create_trade_plan(
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            volume=volume,
            conditions=conditions,
            expires_hours=expires_hours,
            notes=notes or f"CHOCH {choch_type.upper()} detection plan"
        )
    
    def create_rejection_wick_plan(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        volume: float = 0.01,
        price_tolerance: Optional[float] = None,
        expires_hours: int = 24,
        notes: str = None
    ) -> Dict[str, Any]:
        """Create a rejection wick-based trade plan"""
        
        # Auto-calculate tolerance if not provided
        if price_tolerance is None:
            price_tolerance = get_price_tolerance(symbol)
        
        conditions = {
            "rejection_wick": True,
            "price_near": entry_price,
            "tolerance": price_tolerance
        }
        
        return self.create_trade_plan(
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            volume=volume,
            conditions=conditions,
            expires_hours=expires_hours,
            notes=notes or "Rejection wick detection plan"
        )
    
    def create_bracket_trade_plan(
        self,
        symbol: str,
        buy_entry: float,
        buy_sl: float,
        buy_tp: float,
        sell_entry: float,
        sell_sl: float,
        sell_tp: float,
        volume: float = 0.01,
        conditions: Dict[str, Any] = None,
        expires_hours: int = 24,
        notes: str = None
    ) -> Dict[str, Any]:
        """
        Create a bracket trade auto-execution plan (OCO - One Cancels Other).
        
        Creates two separate trade plans (BUY and SELL) that monitor conditions.
        When one plan executes, the other is automatically cancelled.
        Ideal for range breakouts, consolidation patterns, and news events.
        
        Args:
            symbol: Trading symbol
            buy_entry: Entry price for BUY order
            buy_sl: Stop loss for BUY order
            buy_tp: Take profit for BUY order
            sell_entry: Entry price for SELL order
            sell_sl: Stop loss for SELL order
            sell_tp: Take profit for SELL order
            volume: Position size for both orders (default: 0.01)
            conditions: Market conditions to monitor (applied to both plans)
            expires_hours: Plan expiry in hours (default: 24)
            notes: Plan description
            
        Returns:
            Dict with both plan IDs and bracket trade info
        """
        # Ensure volume defaults to 0.01 if not specified or is 0
        if volume is None or volume == 0:
            volume = 0.01
            logger.info(f"Volume not specified or is 0 for bracket trade, defaulting to 0.01")
        
        # Generate bracket trade ID
        bracket_id = f"bracket_{uuid.uuid4().hex[:8]}"
        
        # Default conditions if not provided
        if not conditions:
            # Default: price breakout conditions
            buy_tolerance = get_price_tolerance(symbol)
            sell_tolerance = get_price_tolerance(symbol)
            
            conditions = {
                "price_above": buy_entry,  # For BUY plan
                "price_below": sell_entry,  # For SELL plan
                "price_near": (buy_entry + sell_entry) / 2,  # Midpoint for monitoring
                "tolerance": max(buy_tolerance, sell_tolerance)
            }
        
        # Create BUY plan
        buy_conditions = conditions.copy()
        buy_conditions["price_above"] = buy_entry
        buy_conditions["bracket_trade_id"] = bracket_id
        buy_conditions["bracket_side"] = "buy"
        
        buy_plan = self.create_trade_plan(
            symbol=symbol,
            direction="BUY",
            entry_price=buy_entry,
            stop_loss=buy_sl,
            take_profit=buy_tp,
            volume=volume,
            conditions=buy_conditions,
            expires_hours=expires_hours,
            notes=(notes or "Bracket trade BUY") + f" (Bracket: {bracket_id})"
        )
        
        # Create SELL plan
        sell_conditions = conditions.copy()
        sell_conditions["price_below"] = sell_entry
        sell_conditions["bracket_trade_id"] = bracket_id
        sell_conditions["bracket_side"] = "sell"
        
        sell_plan = self.create_trade_plan(
            symbol=symbol,
            direction="SELL",
            entry_price=sell_entry,
            stop_loss=sell_sl,
            take_profit=sell_tp,
            volume=volume,
            conditions=sell_conditions,
            expires_hours=expires_hours,
            notes=(notes or "Bracket trade SELL") + f" (Bracket: {bracket_id})"
        )
        
        return {
            "success": True,
            "bracket_trade_id": bracket_id,
            "buy_plan_id": buy_plan.get("plan_id"),
            "sell_plan_id": sell_plan.get("plan_id"),
            "message": f"Bracket trade plan created: {bracket_id}. When one side executes, the other will be cancelled automatically.",
            "buy_plan": buy_plan,
            "sell_plan": sell_plan
        }
    
    def create_order_block_plan(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        volume: float = 0.01,
        order_block_type: str = "auto",  # "bull", "bear", or "auto"
        min_validation_score: int = 60,  # Minimum validation score (0-100)
        price_tolerance: Optional[float] = None,
        expires_hours: int = 24,
        notes: str = None
    ) -> Dict[str, Any]:
        """
        Create an order block-based trade plan.
        
        Monitors for institutional order blocks (OB) with comprehensive 10-parameter validation:
        - Anchor candle identification
        - Displacement/structure shift (mandatory)
        - FVG presence
        - Volume spike confirmation
        - Liquidity grab detection
        - Session context validation
        - Higher timeframe alignment
        - Structural context
        - Order block freshness
        - VWAP + liquidity confluence
        
        Args:
            symbol: Trading symbol
            direction: "BUY" or "SELL"
            entry_price: Entry price (typically near expected OB zone)
            stop_loss: Stop loss price
            take_profit: Take profit price
            volume: Position size (default: 0.01)
            order_block_type: "bull", "bear", or "auto" (auto-detect direction)
            min_validation_score: Minimum validation score required (default: 60/100)
            price_tolerance: Price tolerance for entry (auto-calculated if None)
            expires_hours: Plan expiry in hours (default: 24)
            notes: Optional plan description
        """
        
        # Auto-calculate tolerance if not provided
        if price_tolerance is None:
            price_tolerance = get_price_tolerance(symbol)
        
        conditions = {
            "order_block": True,
            "order_block_type": order_block_type.lower(),  # "bull", "bear", or "auto"
            "min_validation_score": min_validation_score,
            "price_near": entry_price,
            "tolerance": price_tolerance,
            "timeframe": "M1"  # Order blocks are primarily M1 with M5 validation
        }
        
        return self.create_trade_plan(
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            volume=volume,
            conditions=conditions,
            expires_hours=expires_hours,
            notes=notes or f"Order block {order_block_type.upper()} detection plan (M1-M5 validated, min score: {min_validation_score})"
        )
    
    def create_price_breakout_plan(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        volume: float = 0.01,
        breakout_type: str = "above",  # "above" or "below"
        expires_hours: int = 24,
        notes: str = None
    ) -> Dict[str, Any]:
        """Create a price breakout-based trade plan"""
        
        if breakout_type == "above":
            conditions = {
                "price_above": entry_price
            }
        else:
            conditions = {
                "price_below": entry_price
            }
        
        return self.create_trade_plan(
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            volume=volume,
            conditions=conditions,
            expires_hours=expires_hours,
            notes=notes or f"Price {breakout_type} breakout plan"
        )
    
    def create_range_scalp_plan(
        self,
        symbol: str,
        direction: str,
        entry_price: float,
        stop_loss: float,
        take_profit: float,
        volume: float = 0.01,
        min_confluence: int = 80,
        price_tolerance: float = None,
        expires_hours: int = 8,
        notes: str = None
    ) -> Dict[str, Any]:
        """
        Create a range scalping auto-execution plan.
        
        Monitors for:
        - Range scalping confluence score >= min_confluence (default: 80)
        - Structure confirmation (CHOCH/BOS) on M15
        - Price near entry zone
        
        Args:
            symbol: Trading symbol
            direction: "BUY" or "SELL"
            entry_price: Entry price for the range scalp
            stop_loss: Stop loss price
            take_profit: Take profit price
            volume: Position size (default: 0.01)
            min_confluence: Minimum confluence score required (default: 80)
            price_tolerance: Price tolerance for entry (auto-calculated if None)
            expires_hours: Plan expiry in hours (default: 8 for range scalping)
            notes: Optional plan description
        """
        
        # Auto-calculate tolerance based on symbol if not provided
        if price_tolerance is None:
            price_tolerance = get_price_tolerance(symbol)
        
        # Range scalping conditions
        conditions = {
            "range_scalp_confluence": min_confluence,  # Monitor for confluence >= this
            "structure_confirmation": True,  # Require CHOCH/BOS confirmation
            "structure_timeframe": "M15",  # M15 timeframe for structure
            "price_near": entry_price,
            "tolerance": price_tolerance,
            "plan_type": "range_scalp"  # Mark as range scalping plan
        }
        
        return self.create_trade_plan(
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            stop_loss=stop_loss,
            take_profit=take_profit,
            volume=volume,
            conditions=conditions,
            expires_hours=expires_hours,
            notes=notes or f"Range scalping {direction} plan (confluence >= {min_confluence})"
        )
    
    def cancel_plan(self, plan_id: str) -> Dict[str, Any]:
        """Cancel a trade plan"""
        success = self.auto_system.cancel_plan(plan_id)
        
        if success:
            return {
                "success": True,
                "message": f"Trade plan {plan_id} cancelled successfully"
            }
        else:
            return {
                "success": False,
                "message": f"Failed to cancel trade plan {plan_id}"
            }
    
    def get_plan_status(self, plan_id: str = None) -> Dict[str, Any]:
        """Get status of trade plans"""
        status = self.auto_system.get_status()
        
        if plan_id:
            # Get specific plan status
            # First check in-memory plans (pending only)
            plan = self.auto_system.plans.get(plan_id)
            # If not found, query database (for executed/cancelled/expired plans)
            if not plan:
                plan = self.auto_system.get_plan_by_id(plan_id)
            if plan:
                return {
                    "success": True,
                    "plan": {
                        "plan_id": plan.plan_id,
                        "symbol": plan.symbol,
                        "direction": plan.direction,
                        "entry_price": plan.entry_price,
                        "stop_loss": plan.stop_loss,
                        "take_profit": plan.take_profit,
                        "volume": plan.volume,
                        "status": plan.status,
                        "created_at": plan.created_at,
                        "expires_at": plan.expires_at,
                        "executed_at": plan.executed_at,
                        "ticket": plan.ticket,
                        "notes": plan.notes
                    }
                }
            else:
                return {
                    "success": False,
                    "message": f"Plan {plan_id} not found"
                }
        else:
            # Get all plans status
            def _get(p, key, default=None):
                try:
                    return getattr(p, key)
                except Exception:
                    try:
                        return p.get(key, default) if isinstance(p, dict) else default
                    except Exception:
                        return default
            return {
                "success": True,
                "system_status": status,
                "plans": [
                    {
                        "plan_id": _get(plan, "plan_id"),
                        "symbol": _get(plan, "symbol"),
                        "direction": _get(plan, "direction"),
                        "entry_price": _get(plan, "entry_price"),
                        "stop_loss": _get(plan, "stop_loss"),
                        "take_profit": _get(plan, "take_profit"),
                        "volume": _get(plan, "volume"),
                        "status": _get(plan, "status"),
                        "created_at": _get(plan, "created_at"),
                        "expires_at": _get(plan, "expires_at"),
                        "notes": _get(plan, "notes"),
                        "conditions": _get(plan, "conditions"),
                    }
                    for plan in (status.get("plans", []) if isinstance(status, dict) else [])
                ]
            }

# Global instance
chatgpt_auto_execution = ChatGPTAutoExecution()

def get_chatgpt_auto_execution() -> ChatGPTAutoExecution:
    """Get the global ChatGPT auto execution instance"""
    return chatgpt_auto_execution
