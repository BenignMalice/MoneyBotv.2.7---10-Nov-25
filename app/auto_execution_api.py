"""
Auto Execution API Endpoints
Provides API endpoints for ChatGPT to create and manage trade plans.
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Dict, Any, Optional, List
from chatgpt_auto_execution_integration import get_chatgpt_auto_execution
from auto_execution_system import get_auto_execution_system
from infra.tolerance_helper import get_price_tolerance

router = APIRouter(prefix="/auto-execution", tags=["Auto Execution"])

# Dependency to verify API key
def verify_api_key():
    # TODO: Implement API key verification
    return True

class TradePlanRequest(BaseModel):
    symbol: str
    direction: str
    entry_price: float
    stop_loss: float
    take_profit: float
    volume: float = 0.01
    conditions: Optional[Dict[str, Any]] = None
    expires_hours: int = 24
    notes: Optional[str] = None

class CHOCHPlanRequest(BaseModel):
    symbol: str
    direction: str
    entry_price: float
    stop_loss: float
    take_profit: float
    volume: float = 0.01
    choch_type: str = "bear"  # "bear" or "bull"
    price_tolerance: Optional[float] = None  # Auto-calculated based on symbol if None
    expires_hours: int = 24
    notes: Optional[str] = None

class RejectionWickPlanRequest(BaseModel):
    symbol: str
    direction: str
    entry_price: float
    stop_loss: float
    take_profit: float
    volume: float = 0.01
    price_tolerance: Optional[float] = None  # Auto-calculated based on symbol if None
    expires_hours: int = 24
    notes: Optional[str] = None

class PriceBreakoutPlanRequest(BaseModel):
    symbol: str
    direction: str
    entry_price: float
    stop_loss: float
    take_profit: float
    volume: float = 0.01
    breakout_type: str = "above"  # "above" or "below"
    expires_hours: int = 24
    notes: Optional[str] = None

class RangeScalpPlanRequest(BaseModel):
    symbol: str
    direction: str
    entry_price: float
    stop_loss: float
    take_profit: float
    volume: float = 0.01
    min_confluence: int = 80  # Minimum confluence score required
    price_tolerance: Optional[float] = None  # Auto-calculated if None
    expires_hours: int = 8  # Default 8 hours for range scalping
    notes: Optional[str] = None

class OrderBlockPlanRequest(BaseModel):
    symbol: str
    direction: str
    entry_price: float
    stop_loss: float
    take_profit: float
    volume: float = 0.01
    order_block_type: str = "auto"  # "bull", "bear", or "auto"
    min_validation_score: int = 60  # Minimum validation score (0-100)
    price_tolerance: Optional[float] = None  # Auto-calculated if None
    expires_hours: int = 24
    notes: Optional[str] = None

class BracketTradePlanRequest(BaseModel):
    symbol: str
    buy_entry: float
    buy_sl: float
    buy_tp: float
    sell_entry: float
    sell_sl: float
    sell_tp: float
    volume: float = 0.01
    conditions: Optional[Dict[str, Any]] = None  # Optional conditions for both sides
    expires_hours: int = 24
    notes: Optional[str] = None

@router.post("/create-plan", dependencies=[Depends(verify_api_key)])
async def create_trade_plan(request: TradePlanRequest):
    """Create a general trade plan for auto execution"""
    try:
        auto_execution = get_chatgpt_auto_execution()
        
        result = auto_execution.create_trade_plan(
            symbol=request.symbol,
            direction=request.direction,
            entry_price=request.entry_price,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
            volume=request.volume,
            conditions=request.conditions,
            expires_hours=request.expires_hours,
            notes=request.notes
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create trade plan: {str(e)}")

@router.post("/create-choch-plan", dependencies=[Depends(verify_api_key)])
async def create_choch_plan(request: CHOCHPlanRequest):
    """Create a CHOCH-based trade plan for auto execution"""
    try:
        auto_execution = get_chatgpt_auto_execution()
        
        # Auto-calculate tolerance if not provided
        price_tolerance = request.price_tolerance
        if price_tolerance is None:
            price_tolerance = get_price_tolerance(request.symbol)
        
        result = auto_execution.create_choch_plan(
            symbol=request.symbol,
            direction=request.direction,
            entry_price=request.entry_price,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
            volume=request.volume,
            choch_type=request.choch_type,
            price_tolerance=price_tolerance,
            expires_hours=request.expires_hours,
            notes=request.notes
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create CHOCH plan: {str(e)}")

@router.post("/create-rejection-wick-plan", dependencies=[Depends(verify_api_key)])
async def create_rejection_wick_plan(request: RejectionWickPlanRequest):
    """Create a rejection wick-based trade plan for auto execution"""
    try:
        auto_execution = get_chatgpt_auto_execution()
        
        # Auto-calculate tolerance if not provided
        price_tolerance = request.price_tolerance
        if price_tolerance is None:
            price_tolerance = get_price_tolerance(request.symbol)
        
        result = auto_execution.create_rejection_wick_plan(
            symbol=request.symbol,
            direction=request.direction,
            entry_price=request.entry_price,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
            volume=request.volume,
            price_tolerance=price_tolerance,
            expires_hours=request.expires_hours,
            notes=request.notes
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create rejection wick plan: {str(e)}")

@router.post("/create-price-breakout-plan", dependencies=[Depends(verify_api_key)])
async def create_price_breakout_plan(request: PriceBreakoutPlanRequest):
    """Create a price breakout-based trade plan for auto execution"""
    try:
        auto_execution = get_chatgpt_auto_execution()
        
        result = auto_execution.create_price_breakout_plan(
            symbol=request.symbol,
            direction=request.direction,
            entry_price=request.entry_price,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
            volume=request.volume,
            breakout_type=request.breakout_type,
            expires_hours=request.expires_hours,
            notes=request.notes
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create price breakout plan: {str(e)}")

@router.post("/create-range-scalp-plan", dependencies=[Depends(verify_api_key)])
async def create_range_scalp_plan(request: RangeScalpPlanRequest):
    """Create a range scalping auto-execution plan"""
    try:
        auto_execution = get_chatgpt_auto_execution()
        
        result = auto_execution.create_range_scalp_plan(
            symbol=request.symbol,
            direction=request.direction,
            entry_price=request.entry_price,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
            volume=request.volume,
            min_confluence=request.min_confluence,
            price_tolerance=request.price_tolerance,
            expires_hours=request.expires_hours,
            notes=request.notes
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create range scalp plan: {str(e)}")

@router.post("/create-order-block-plan", dependencies=[Depends(verify_api_key)])
async def create_order_block_plan(request: OrderBlockPlanRequest):
    """Create an order block-based trade plan for auto execution"""
    try:
        auto_execution = get_chatgpt_auto_execution()
        
        # Auto-calculate tolerance if not provided
        price_tolerance = request.price_tolerance
        if price_tolerance is None:
            price_tolerance = get_price_tolerance(request.symbol)
        
        result = auto_execution.create_order_block_plan(
            symbol=request.symbol,
            direction=request.direction,
            entry_price=request.entry_price,
            stop_loss=request.stop_loss,
            take_profit=request.take_profit,
            volume=request.volume,
            order_block_type=request.order_block_type,
            min_validation_score=request.min_validation_score,
            price_tolerance=price_tolerance,
            expires_hours=request.expires_hours,
            notes=request.notes
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create order block plan: {str(e)}")

@router.post("/create-bracket-trade-plan", dependencies=[Depends(verify_api_key)])
async def create_bracket_trade_plan(request: BracketTradePlanRequest):
    """Create a bracket trade plan (OCO - One Cancels Other) for auto execution"""
    try:
        auto_execution = get_chatgpt_auto_execution()
        
        result = auto_execution.create_bracket_trade_plan(
            symbol=request.symbol,
            buy_entry=request.buy_entry,
            buy_sl=request.buy_sl,
            buy_tp=request.buy_tp,
            sell_entry=request.sell_entry,
            sell_sl=request.sell_sl,
            sell_tp=request.sell_tp,
            volume=request.volume,
            conditions=request.conditions,
            expires_hours=request.expires_hours,
            notes=request.notes
        )
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to create bracket trade plan: {str(e)}")

@router.post("/cancel-plan/{plan_id}", dependencies=[Depends(verify_api_key)])
async def cancel_plan(plan_id: str):
    """Cancel a trade plan"""
    try:
        auto_execution = get_chatgpt_auto_execution()
        
        result = auto_execution.cancel_plan(plan_id)
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to cancel plan: {str(e)}")

@router.get("/status", dependencies=[Depends(verify_api_key)])
async def get_status(plan_id: Optional[str] = None):
    """Get status of trade plans"""
    try:
        auto_execution = get_chatgpt_auto_execution()
        
        result = auto_execution.get_plan_status(plan_id)
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get status: {str(e)}")

@router.get("/system-status", dependencies=[Depends(verify_api_key)])
async def get_system_status():
    """Get auto execution system status"""
    try:
        auto_system = get_auto_execution_system()
        
        status = auto_system.get_status()
        
        return {
            "success": True,
            "system_status": status
        }
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to get system status: {str(e)}")
