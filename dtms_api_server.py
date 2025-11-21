"""
DTMS API Server
HTTP API server for accessing DTMS system from external processes
"""

import asyncio
import json
import logging
from typing import Dict, Any, Optional
from datetime import datetime
import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

# Import DTMS functions
from dtms_integration import (
    get_dtms_system_status,
    get_dtms_trade_status,
    get_dtms_action_history,
    get_dtms_engine,
    start_dtms_monitoring
)

logger = logging.getLogger(__name__)

# Create FastAPI app
app = FastAPI(
    title="DTMS API Server",
    description="API server for accessing DTMS (Defensive Trade Management System)",
    version="1.0.0"
)

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Pydantic models
class DTMSStatusResponse(BaseModel):
    success: bool
    summary: str
    dtms_status: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

class DTMSTradeInfoResponse(BaseModel):
    success: bool
    summary: str
    trade_info: Optional[Dict[str, Any]] = None
    error: Optional[str] = None

class DTMSActionHistoryResponse(BaseModel):
    success: bool
    summary: str
    action_history: Optional[list] = None
    total_actions: int = 0
    error: Optional[str] = None

@app.get("/")
async def root():
    """Root endpoint"""
    return {
        "message": "DTMS API Server",
        "version": "1.0.0",
        "status": "running",
        "timestamp": datetime.now().isoformat()
    }

@app.get("/health")
async def health_check():
    """Health check endpoint"""
    try:
        # Try to get DTMS status to verify system is working
        status = get_dtms_system_status()
        if status and not status.get('error'):
            return {
                "status": "healthy",
                "dtms_available": True,
                "timestamp": datetime.now().isoformat()
            }
        else:
            return {
                "status": "degraded",
                "dtms_available": False,
                "error": status.get('error', 'DTMS not available') if status else 'DTMS not available',
                "timestamp": datetime.now().isoformat()
            }
    except Exception as e:
        return {
            "status": "unhealthy",
            "dtms_available": False,
            "error": str(e),
            "timestamp": datetime.now().isoformat()
        }

@app.get("/dtms/status", response_model=DTMSStatusResponse)
async def get_dtms_status():
    """Get DTMS system status"""
    try:
        status = get_dtms_system_status()
        
        if status and not status.get('error'):
            # Derive monitoring flag more robustly using the live engine if needed
            monitoring_flag = status.get('monitoring_active', False)
            if not monitoring_flag:
                try:
                    engine = get_dtms_engine()
                    if engine:
                        monitoring_flag = bool(getattr(engine, 'monitoring_active', False))
                except Exception:
                    pass

            return DTMSStatusResponse(
                success=True,
                summary=f"DTMS system is active with {status.get('active_trades', 0)} trades monitored",
                dtms_status={
                    "system_active": monitoring_flag,
                    "uptime": status.get('uptime_human', 'Unknown'),
                    "active_trades": status.get('active_trades', 0),
                    "trades_by_state": status.get('trades_by_state', {}),
                    "performance": status.get('performance', {}),
                    "last_check": status.get('last_check_human', 'Unknown')
                }
            )
        else:
            error_msg = status.get('error', 'DTMS system not available') if status else 'DTMS system not available'
            return DTMSStatusResponse(
                success=False,
                summary=f"DTMS system is not available: {error_msg}",
                error=error_msg,
                dtms_status={
                    "system_active": False,
                    "error": error_msg
                }
            )
            
    except Exception as e:
        error_msg = f"Failed to get DTMS status: {str(e)}"
        return DTMSStatusResponse(
            success=False,
            summary=error_msg,
            error=error_msg
        )

@app.get("/dtms/trade/{ticket}", response_model=DTMSTradeInfoResponse)
async def get_dtms_trade_info(ticket: int):
    """Get DTMS information for a specific trade"""
    try:
        trade_info = get_dtms_trade_status(ticket)
        # Enrich with MT5 position details and protection status
        mt5_details = {}
        protection_active = False
        try:
            engine = get_dtms_engine()
            if engine:
                # Active if monitoring and ticket tracked
                protection_active = bool(getattr(engine, 'monitoring_active', False)) and (
                    str(ticket) in getattr(engine, 'state_machine').active_trades or
                    ticket in getattr(engine, 'state_machine').active_trades
                )
        except Exception:
            pass
        try:
            from infra.mt5_service import MT5Service
            mt5_service = MT5Service()
            if mt5_service.connect():
                pos_list = mt5_service.list_positions()
                for p in pos_list or []:
                    if int(p.get('ticket')) == int(ticket):
                        # Map MT5 numeric type to human-readable
                        order_type_val = p.get('type')
                        if isinstance(order_type_val, (int, float)):
                            order_type_str = 'BUY' if int(order_type_val) == 0 else 'SELL'
                        else:
                            order_type_str = str(order_type_val) if order_type_val is not None else None

                        mt5_details = {
                            "symbol": p.get('symbol'),
                            "type": order_type_str,
                            "volume": p.get('volume'),
                            "open_price": p.get('price_open'),
                            "current_price": p.get('price_current'),
                            "profit": p.get('profit'),
                            "sl": p.get('sl'),
                            "tp": p.get('tp')
                        }
                        break
        except Exception:
            pass
        
        if trade_info and not trade_info.get('error'):
            return DTMSTradeInfoResponse(
                success=True,
                summary=f"Trade {ticket} is in {trade_info.get('state', 'Unknown')} state with score {trade_info.get('current_score', 0)}",
                trade_info={
                    "ticket": trade_info.get('ticket'),
                    "symbol": mt5_details.get('symbol') or trade_info.get('symbol'),
                    "state": trade_info.get('state'),
                    "current_score": trade_info.get('current_score'),
                    "state_entry_time": trade_info.get('state_entry_time_human'),
                    "warnings": trade_info.get('warnings', {}),
                    "actions_taken": trade_info.get('actions_taken', []),
                    "performance": trade_info.get('performance', {}),
                    "type": mt5_details.get('type'),
                    "volume": mt5_details.get('volume'),
                    "open_price": mt5_details.get('open_price'),
                    "current_price": mt5_details.get('current_price'),
                    "profit": mt5_details.get('profit'),
                    "sl": mt5_details.get('sl'),
                    "tp": mt5_details.get('tp'),
                    "protection_active": protection_active
                }
            )
        else:
            error_msg = trade_info.get('error', 'Trade not found in DTMS') if trade_info else 'Trade not found in DTMS'
            return DTMSTradeInfoResponse(
                success=False,
                summary=f"Could not get DTMS info for trade {ticket}: {error_msg}",
                error=error_msg,
                trade_info=None
            )
            
    except Exception as e:
        error_msg = f"Failed to get DTMS trade info: {str(e)}"
        return DTMSTradeInfoResponse(
            success=False,
            summary=error_msg,
            error=error_msg
        )

@app.get("/dtms/actions", response_model=DTMSActionHistoryResponse)
async def get_dtms_action_history_endpoint():
    """Get DTMS action history"""
    try:
        history = get_dtms_action_history()
        
        if history and len(history) > 0:
            # Return last 10 actions
            recent_actions = history[-10:] if len(history) > 10 else history
            
            return DTMSActionHistoryResponse(
                success=True,
                summary=f"Retrieved {len(recent_actions)} recent DTMS actions from {len(history)} total actions",
                action_history=[
                    {
                        "action_type": action.get('action_type'),
                        "ticket": action.get('ticket'),
                        "symbol": action.get('symbol'),
                        "success": action.get('success'),
                        "timestamp": action.get('time_human'),
                        "details": action.get('details', {})
                    }
                    for action in recent_actions
                ],
                total_actions=len(history)
            )
        else:
            return DTMSActionHistoryResponse(
                success=True,
                summary="No DTMS actions found in history",
                action_history=[],
                total_actions=0
            )
            
    except Exception as e:
        error_msg = f"Failed to get DTMS action history: {str(e)}"
        return DTMSActionHistoryResponse(
            success=False,
            summary=error_msg,
            error=error_msg
        )

@app.post("/dtms/initialize")
async def initialize_dtms_system():
    """Initialize the DTMS system"""
    try:
        from infra.mt5_service import MT5Service
        from infra.binance_service import BinanceService
        from dtms_integration import initialize_dtms, start_dtms_monitoring
        
        logger.info("Initializing DTMS system via API...")
        
        # Initialize MT5 service
        mt5_service = MT5Service()
        if not mt5_service.connect():
            return {
                "success": False,
                "summary": "Failed to connect to MT5",
                "error": "MT5 connection failed"
            }
        
        # Initialize Binance service (optional)
        try:
            binance_service = BinanceService()
        except Exception as e:
            logger.warning(f"Binance service not available: {e}")
            binance_service = None
        
        # Initialize DTMS system
        success = initialize_dtms(
            mt5_service=mt5_service,
            binance_service=binance_service,
            telegram_service=None
        )
        
        if success:
            # Start DTMS monitoring
            monitoring_started = start_dtms_monitoring()
            
            return {
                "success": True,
                "summary": "DTMS system initialized and monitoring started successfully",
                "dtms_status": {
                    "system_active": monitoring_started,
                    "mt5_connected": True,
                    "binance_available": binance_service is not None
                }
            }
        else:
            return {
                "success": False,
                "summary": "Failed to initialize DTMS system",
                "error": "DTMS initialization failed"
            }
            
    except Exception as e:
        return {
            "success": False,
            "summary": f"Error initializing DTMS system: {str(e)}",
            "error": str(e)
        }

@app.post("/dtms/trade/enable")
async def enable_dtms_for_trade(trade_data: dict):
    """Enable DTMS protection for a specific trade"""
    try:
        from dtms_integration import add_trade_to_dtms
        
        # Extract trade data
        ticket = trade_data.get("ticket")
        symbol = trade_data.get("symbol")
        direction = trade_data.get("direction")
        entry_price = trade_data.get("entry")
        volume = trade_data.get("volume", 0)
        stop_loss = trade_data.get("stop_loss")
        take_profit = trade_data.get("take_profit")
        
        if not all([ticket, symbol, direction, entry_price]):
            return {
                "success": False,
                "summary": "Missing required trade data",
                "error": "ticket, symbol, direction, and entry are required"
            }
        
        # Add trade to DTMS monitoring
        success = add_trade_to_dtms(
            ticket=ticket,
            symbol=symbol,
            direction=direction,
            entry_price=entry_price,
            volume=volume,
            stop_loss=stop_loss,
            take_profit=take_profit
        )
        
        if success:
            return {
                "success": True,
                "summary": f"DTMS protection enabled for ticket {ticket}",
                "trade_info": {
                    "ticket": ticket,
                    "symbol": symbol,
                    "direction": direction,
                    "entry_price": entry_price,
                    "volume": volume,
                    "stop_loss": stop_loss,
                    "take_profit": take_profit
                }
            }
        else:
            return {
                "success": False,
                "summary": f"Failed to enable DTMS protection for ticket {ticket}",
                "error": "DTMS add_trade_to_dtms returned False"
            }
            
    except Exception as e:
        return {
            "success": False,
            "summary": f"Error enabling DTMS protection: {str(e)}",
            "error": str(e)
        }

@app.get("/dtms/engine")
async def get_dtms_engine_info():
    """Get DTMS engine information"""
    try:
        engine = get_dtms_engine()
        if engine:
            return {
                "success": True,
                "summary": "DTMS engine is available",
                "engine_info": {
                    "monitoring_active": engine.monitoring_active,
                    "active_trades_count": len(engine.state_machine.active_trades),
                    "last_fast_check": engine.last_fast_check,
                    "last_deep_check": engine.last_deep_check
                }
            }
        else:
            return {
                "success": False,
                "summary": "DTMS engine is not available",
                "error": "DTMS engine not initialized"
            }
    except Exception as e:
        return {
            "success": False,
            "summary": f"Failed to get DTMS engine info: {str(e)}",
            "error": str(e)
        }

def start_dtms_api_server(host: str = "127.0.0.1", port: int = 8002):
    """Start the DTMS API server"""
    logger.info(f"🚀 Starting DTMS API server on {host}:{port}")
    uvicorn.run(app, host=host, port=port, log_level="info")

async def auto_initialize_dtms():
    """Auto-initialize DTMS system on startup"""
    try:
        logger.info("Auto-initializing DTMS system on startup...")
        
        # Initialize MT5 service
        from infra.mt5_service import MT5Service
        from infra.binance_service import BinanceService
        from dtms_integration import initialize_dtms
        
        mt5_service = MT5Service()
        if not mt5_service.connect():
            logger.error("Failed to connect to MT5 during auto-initialization")
            return False
        
        # Initialize Binance service (optional)
        try:
            binance_service = BinanceService()
        except Exception as e:
            logger.warning(f"Binance service not available during auto-init: {e}")
            binance_service = None
        
        # Initialize DTMS system
        success = initialize_dtms(
            mt5_service=mt5_service,
            binance_service=binance_service,
            telegram_service=None
        )
        
        if success:
            try:
                start_dtms_monitoring()
                logger.info("✅ DTMS system auto-initialized and monitoring started on startup")
            except Exception as e:
                logger.warning(f"DTMS monitoring not started on auto-init: {e}")
            return True
        else:
            logger.error("❌ Failed to auto-initialize DTMS system")
            return False
            
    except Exception as e:
        logger.error(f"❌ Error during DTMS auto-initialization: {e}")
        return False

if __name__ == "__main__":
    # Setup logging
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    # Auto-initialize DTMS on startup
    import asyncio
    asyncio.run(auto_initialize_dtms())
    
    # Start the server
    start_dtms_api_server()
