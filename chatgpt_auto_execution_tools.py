"""
ChatGPT Auto Execution Tools
Tools for ChatGPT to create and manage auto-executing trade plans.
"""

import asyncio
import httpx
from typing import Dict, Any, Optional
from infra.tolerance_helper import get_price_tolerance

async def tool_create_auto_trade_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    """Create a trade plan that will be monitored and executed automatically when conditions are met"""
    
    try:
        # Convert trigger_type/trigger_value to conditions format if present
        conditions = args.get("conditions", {})
        
        # Handle trigger_type and trigger_value parameters (ChatGPT may send these instead of conditions)
        trigger_type = args.get("trigger_type")
        trigger_value = args.get("trigger_value")
        
        if trigger_type and trigger_value and not conditions:
            entry_price = args.get("entry") or args.get("entry_price")
            symbol = args.get("symbol", "").upper()
            # Remove 'c' suffix if present for tolerance calculation
            symbol_base = symbol.rstrip('C')
            
            # Convert to proper conditions format
            if trigger_type.lower() == "structure":
                if trigger_value.upper() in ["CHOCH_BULL", "BOS_BULL", "CHANGE_OF_CHARACTER_BULL"]:
                    conditions["choch_bull"] = True
                    conditions["timeframe"] = args.get("timeframe", "M5")
                    # Add price_near condition with appropriate tolerance
                    tolerance = get_price_tolerance(symbol_base)
                    conditions["price_near"] = entry_price
                    conditions["tolerance"] = tolerance
                elif trigger_value.upper() in ["CHOCH_BEAR", "BOS_BEAR", "CHANGE_OF_CHARACTER_BEAR"]:
                    conditions["choch_bear"] = True
                    conditions["timeframe"] = args.get("timeframe", "M5")
                    # Add price_near condition
                    tolerance = get_price_tolerance(symbol)
                    conditions["price_near"] = entry_price
                    conditions["tolerance"] = tolerance
            elif trigger_type.lower() == "rejection_wick":
                conditions["rejection_wick"] = True
                conditions["timeframe"] = args.get("timeframe", "M5")
                tolerance = get_price_tolerance(symbol)
                conditions["price_near"] = entry_price
                conditions["tolerance"] = tolerance
            elif trigger_type.lower() == "price":
                if trigger_value.upper() in ["ABOVE", "BREAKOUT_ABOVE"]:
                    conditions["price_above"] = entry_price
                elif trigger_value.upper() in ["BELOW", "BREAKOUT_BELOW"]:
                    conditions["price_below"] = entry_price
                else:
                    # Default to price_near
                    tolerance = get_price_tolerance(symbol)
                    conditions["price_near"] = entry_price
                    conditions["tolerance"] = tolerance
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "http://localhost:8000/auto-execution/create-plan",
                json={
                    "symbol": args.get("symbol"),
                    "direction": args.get("direction"),
                    "entry_price": args.get("entry") or args.get("entry_price"),
                    "stop_loss": args.get("stop_loss"),
                    "take_profit": args.get("take_profit"),
                    "volume": args.get("volume", 0.01),
                    "conditions": conditions,
                    "expires_hours": args.get("expires_hours", 24),
                    "notes": args.get("notes") or args.get("reasoning")
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                return {
                    "summary": f"SUCCESS: Auto Trade Plan Created: {data.get('plan_id', 'Unknown')}",
                    "data": data
                }
            else:
                return {
                    "summary": f"ERROR: Failed to create auto trade plan: {response.status_code}",
                    "data": {"error": response.text}
                }
                
    except Exception as e:
        return {
            "summary": f"ERROR: Error creating auto trade plan: {str(e)}",
            "data": {"error": str(e)}
        }

async def tool_create_choch_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    """Create a CHOCH-based trade plan for auto execution"""
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "http://localhost:8000/auto-execution/create-choch-plan",
                json={
                    "symbol": args.get("symbol"),
                    "direction": args.get("direction"),
                    "entry_price": args.get("entry") or args.get("entry_price"),
                    "stop_loss": args.get("stop_loss"),
                    "take_profit": args.get("take_profit"),
                    "volume": args.get("volume", 0.01),
                    "choch_type": args.get("choch_type", "bear"),
                    "price_tolerance": args.get("price_tolerance") or get_price_tolerance(args.get("symbol", "")),
                    "expires_hours": args.get("expires_hours", 24),
                    "notes": args.get("notes") or args.get("reasoning")
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                return {
                    "summary": f"SUCCESS: CHOCH Plan Created: {data.get('plan_id', 'Unknown')}",
                    "data": data
                }
            else:
                return {
                    "summary": f"ERROR: Failed to create CHOCH plan: {response.status_code}",
                    "data": {"error": response.text}
                }
                
    except Exception as e:
        return {
            "summary": f"ERROR: Error creating CHOCH plan: {str(e)}",
            "data": {"error": str(e)}
        }

async def tool_create_rejection_wick_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    """Create a rejection wick-based trade plan for auto execution"""
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "http://localhost:8000/auto-execution/create-rejection-wick-plan",
                json={
                    "symbol": args.get("symbol"),
                    "direction": args.get("direction"),
                    "entry_price": args.get("entry") or args.get("entry_price"),
                    "stop_loss": args.get("stop_loss"),
                    "take_profit": args.get("take_profit"),
                    "volume": args.get("volume", 0.01),
                    "price_tolerance": args.get("price_tolerance") or get_price_tolerance(args.get("symbol", "")),
                    "expires_hours": args.get("expires_hours", 24),
                    "notes": args.get("notes") or args.get("reasoning")
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                return {
                    "summary": f"SUCCESS: Rejection Wick Plan Created: {data.get('plan_id', 'Unknown')}",
                    "data": data
                }
            else:
                return {
                    "summary": f"ERROR: Failed to create rejection wick plan: {response.status_code}",
                    "data": {"error": response.text}
                }
                
    except Exception as e:
        return {
            "summary": f"ERROR: Error creating rejection wick plan: {str(e)}",
            "data": {"error": str(e)}
        }

async def tool_create_order_block_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    """Create an order block-based trade plan for auto execution"""
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "http://localhost:8000/auto-execution/create-order-block-plan",
                json={
                    "symbol": args.get("symbol"),
                    "direction": args.get("direction"),
                    "entry_price": args.get("entry") or args.get("entry_price"),
                    "stop_loss": args.get("stop_loss"),
                    "take_profit": args.get("take_profit"),
                    "volume": args.get("volume", 0.01),
                    "order_block_type": args.get("order_block_type", "auto"),  # "bull", "bear", or "auto"
                    "min_validation_score": args.get("min_validation_score", 60),  # 0-100
                    "price_tolerance": args.get("price_tolerance") or get_price_tolerance(args.get("symbol", "")),
                    "expires_hours": args.get("expires_hours", 24),
                    "notes": args.get("notes") or args.get("reasoning")
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                return {
                    "summary": f"SUCCESS: Order Block Plan Created: {data.get('plan_id', 'Unknown')}",
                    "data": data
                }
            else:
                return {
                    "summary": f"ERROR: Failed to create order block plan: {response.status_code}",
                    "data": {"error": response.text}
                }
                
    except Exception as e:
        return {
            "summary": f"ERROR: Error creating order block plan: {str(e)}",
            "data": {"error": str(e)}
        }

async def tool_create_bracket_trade_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    """Create a bracket trade plan (OCO - One Cancels Other) for auto execution"""
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "http://localhost:8000/auto-execution/create-bracket-trade-plan",
                json={
                    "symbol": args.get("symbol"),
                    "buy_entry": args.get("buy_entry"),
                    "buy_sl": args.get("buy_sl"),
                    "buy_tp": args.get("buy_tp"),
                    "sell_entry": args.get("sell_entry"),
                    "sell_sl": args.get("sell_sl"),
                    "sell_tp": args.get("sell_tp"),
                    "volume": args.get("volume", 0.01),
                    "conditions": args.get("conditions"),
                    "expires_hours": args.get("expires_hours", 24),
                    "notes": args.get("notes") or args.get("reasoning")
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                return {
                    "summary": f"SUCCESS: Bracket Trade Plan Created: {data.get('bracket_trade_id', 'Unknown')} (BUY: {data.get('buy_plan_id')}, SELL: {data.get('sell_plan_id')})",
                    "data": data
                }
            else:
                return {
                    "summary": f"ERROR: Failed to create bracket trade plan: {response.status_code}",
                    "data": {"error": response.text}
                }
                
    except Exception as e:
        return {
            "summary": f"ERROR: Error creating bracket trade plan: {str(e)}",
            "data": {"error": str(e)}
        }

async def tool_create_range_scalp_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    """Create a range scalping auto-execution plan"""
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "http://localhost:8000/auto-execution/create-range-scalp-plan",
                json={
                    "symbol": args.get("symbol"),
                    "direction": args.get("direction"),
                    "entry_price": args.get("entry") or args.get("entry_price"),
                    "stop_loss": args.get("stop_loss"),
                    "take_profit": args.get("take_profit"),
                    "volume": args.get("volume", 0.01),
                    "min_confluence": args.get("min_confluence", 80),
                    "price_tolerance": args.get("price_tolerance"),
                    "expires_hours": args.get("expires_hours", 8),
                    "notes": args.get("notes") or args.get("reasoning")
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                return {
                    "summary": f"SUCCESS: Range Scalping Plan Created: {data.get('plan_id', 'Unknown')}",
                    "data": data
                }
            else:
                return {
                    "summary": f"ERROR: Failed to create range scalp plan: {response.status_code}",
                    "data": {"error": response.text}
                }
                
    except Exception as e:
        return {
            "summary": f"ERROR: Error creating range scalp plan: {str(e)}",
            "data": {"error": str(e)}
        }

async def tool_cancel_auto_plan(args: Dict[str, Any]) -> Dict[str, Any]:
    """Cancel an auto-executing trade plan"""
    
    try:
        plan_id = args.get("plan_id")
        if not plan_id:
            return {
                "success": False,
                "error": "plan_id is required"
            }
            
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                f"http://localhost:8000/auto-execution/cancel-plan/{plan_id}"
            )
            
            if response.status_code == 200:
                data = response.json()
                return {
                    "summary": f"SUCCESS: Auto Plan Cancelled: {args.get('plan_id', 'Unknown')}",
                    "data": data
                }
            else:
                return {
                    "summary": f"ERROR: Failed to cancel plan: {response.status_code}",
                    "data": {"error": response.text}
                }
                
    except Exception as e:
        return {
            "summary": f"ERROR: Error cancelling plan: {str(e)}",
            "data": {"error": str(e)}
        }

async def tool_get_auto_plan_status(args: Dict[str, Any]) -> Dict[str, Any]:
    """Get status of auto-executing trade plans"""
    
    try:
        plan_id = args.get("plan_id")
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            url = "http://localhost:8000/auto-execution/status"
            if plan_id:
                url += f"?plan_id={plan_id}"
                
            response = await client.get(url)
            
            if response.status_code == 200:
                data = response.json()
                if plan_id:
                    return {
                        "summary": f"Auto Plan Status: {data.get('status', 'Unknown')}",
                        "data": data
                    }
                else:
                    plans = data.get('plans', [])
                    return {
                        "summary": f"Auto Plans: {len(plans)} active plans",
                        "data": data
                    }
            else:
                return {
                    "summary": f"ERROR: Failed to get plan status: {response.status_code}",
                    "data": {"error": response.text}
                }
                
    except Exception as e:
        return {
            "summary": f"ERROR: Error getting plan status: {str(e)}",
            "data": {"error": str(e)}
        }

async def tool_get_auto_system_status(args: Dict[str, Any]) -> Dict[str, Any]:
    """Get auto execution system status"""
    
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(
                "http://localhost:8000/auto-execution/system-status"
            )
            
            if response.status_code == 200:
                data = response.json()
                return {
                    "summary": f"Auto System: {data.get('status', 'Unknown')} - {data.get('pending_plans', 0)} plans",
                    "data": data
                }
            else:
                return {
                    "summary": f"ERROR: Failed to get system status: {response.status_code}",
                    "data": {"error": response.text}
                }
                
    except Exception as e:
        return {
            "summary": f"ERROR: Error getting system status: {str(e)}",
            "data": {"error": str(e)}
        }
