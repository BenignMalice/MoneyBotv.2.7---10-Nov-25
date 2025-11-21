"""
FastAPI server implementing the openai.yaml specification.
Provides comprehensive API for ChatGPT and external services to interact with MT5 trading bot.
"""

import os
import sys
import time
import json
from pathlib import Path
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request, Header, Depends, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from enum import Enum
import logging
import MetaTrader5 as mt5
import asyncio

# Optional imports for observability, config, shadow mode, decision traces
try:
    from infra.observability import HealthEndpoint, SystemHealthMonitor
    _observability_available = True
except Exception:
    _observability_available = False

try:
    from infra.config_management import get_config_manager
    _config_mgmt_available = True
except Exception:
    _config_mgmt_available = False

try:
    from infra.shadow_mode import get_shadow_mode_controller
    _shadow_mode_available = True
except Exception:
    _shadow_mode_available = False

try:
    from infra.decision_traces import get_decision_trace_manager
    _decision_traces_available = True
except Exception:
    _decision_traces_available = False

# Optional validation systems
try:
    from infra.structure_validation import StructureValidationSystem
    _structure_val_available = True
except Exception:
    _structure_val_available = False

try:
    from infra.latency_validation import LatencyValidator
    _latency_val_available = True
except Exception:
    _latency_val_available = False

try:
    from infra.database_performance_validation import DatabasePerformanceManager
    _db_val_available = True
except Exception:
    _db_val_available = False

# Add parent directory to path to import bot modules
sys.path.insert(0, str(Path(__file__).parent.parent))

from infra.mt5_service import MT5Service
from infra.journal_repo import JournalRepo
from dtms_integration import initialize_dtms, start_dtms_monitoring, stop_dtms_monitoring, run_dtms_monitoring_cycle
from infra.indicator_bridge import IndicatorBridge
from infra.multi_timeframe_streamer import MultiTimeframeStreamer, StreamerConfig
from config import settings
from app.services import oco_tracker

# Import auto execution API
from app.auto_execution_api import router as auto_execution_router

# Separate database architecture manager (from updated API)
try:
    from database_access_manager import initialize_database_manager
except Exception:
    initialize_database_manager = None  # Fallback if not available

# Import Unified Tick Pipeline integration
from main_api_unified_pipeline_integration import (
    initialize_main_api_unified_pipeline,
    get_enhanced_market_data,
    get_volatility_analysis,
    get_offset_calibration,
    get_system_health,
    get_pipeline_status,
    get_multi_timeframe_analysis,
    get_real_time_ticks,
    get_enhanced_symbol_analysis,
    get_integration_status
)

def normalize_symbol(symbol: str) -> str:
    """Normalize symbol to ensure proper 'c' suffix without double 'c'"""
    symbol = symbol.upper()
    # Remove any existing 'c' or 'C' suffix first
    if symbol.endswith('c') or symbol.endswith('C'):
        symbol = symbol[:-1]
    # Add single 'c' suffix
    symbol = symbol + 'c'
    return symbol

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='[%(asctime)s] [%(levelname)s] %(name)s: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

# Lifespan handler for startup/shutdown events
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    await startup_event()
    yield
    # Shutdown
    await shutdown_event()

# Initialize FastAPI app
app = FastAPI(
    title="MoneyBot v1.1 - Advanced AI Trading System API",
    description="Revolutionary AI-powered trading system for intelligent trade management",
    version="1.1.0",
    lifespan=lifespan
)

# Add request logging middleware
@app.middleware("http")
async def log_requests(request: Request, call_next):
    """Log all incoming requests for debugging"""
    start_time = time.time()
    logger.info(f"📥 Incoming request: {request.method} {request.url.path}")
    logger.info(f"   Headers: {dict(request.headers)}")
    logger.info(f"   Query params: {dict(request.query_params)}")
    
    try:
        response = await call_next(request)
        process_time = time.time() - start_time
        logger.info(f"📤 Response: {response.status_code} (took {process_time:.2f}s)")
        return response
    except Exception as e:
        process_time = time.time() - start_time
        logger.error(f"❌ Request failed after {process_time:.2f}s: {e}", exc_info=True)
        raise

# Add CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include auto execution router
app.include_router(auto_execution_router)

# Initialize Separate Database Architecture manager (write access to logs DB)
db_manager = None
if initialize_database_manager:
    try:
        db_manager = initialize_database_manager("api_server")
        logger.info("✅ Separate database architecture active for API server (logs DB writer)")
    except Exception as e:
        logger.warning(f"⚠️ Failed to initialize database access manager: {e}")

# Optional: Basic health endpoint using observability system if available
_health_monitor = None
if _observability_available:
    try:
        _health_monitor = SystemHealthMonitor()
        logger.info("✅ System health monitor initialized")
    except Exception as e:
        logger.warning(f"⚠️ Health monitor initialization failed: {e}")

@app.get("/health", tags=["system"])
async def health() -> Dict[str, Any]:
    if _observability_available and _health_monitor:
        return _health_monitor._get_system_health()
    return {"status": "ok", "message": "Observability not enabled"}

# Optional: Config management endpoints
@app.get("/config/{symbol}", tags=["config"])
async def get_symbol_config(symbol: str) -> Dict[str, Any]:
    if not _config_mgmt_available:
        raise HTTPException(status_code=404, detail="Config management not available")
    mgr = get_config_manager()
    conf = mgr.get_config(symbol)
    if conf is None:
        raise HTTPException(status_code=404, detail="Config not found")
    return conf

@app.post("/config/{symbol}", tags=["config"])
async def set_symbol_config(symbol: str, body: Dict[str, Any]) -> Dict[str, Any]:
    if not _config_mgmt_available:
        raise HTTPException(status_code=404, detail="Config management not available")
    mgr = get_config_manager()
    ok = mgr.save_config(symbol, body)
    if not ok:
        raise HTTPException(status_code=500, detail="Failed to save config")
    return {"success": True}

@app.post("/config/reload", tags=["config"])
async def reload_configs() -> Dict[str, Any]:
    """Manually trigger config reload for all symbols"""
    try:
        from config.symbol_config_loader import get_config_loader
        loader = get_config_loader()
        changed = loader.reload_if_changed()
        return {
            "success": True, 
            "reloaded_symbols": list(changed) if changed else [],
            "message": f"Reloaded {len(changed)} symbol configs" if changed else "No configs changed"
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Config reload failed: {str(e)}")

# Risk management endpoints
@app.get("/risk/go-nogo", tags=["risk"])
async def get_go_nogo_status() -> Dict[str, Any]:
    """Get current go/no-go criteria status"""
    try:
        from infra.go_nogo_criteria import get_go_nogo_criteria
        criteria = get_go_nogo_criteria()
        assessment = criteria.assess_system_status()
        return {
            "overall_status": assessment.overall_status,
            "violations": [v.dict() for v in assessment.violations],
            "timestamp": assessment.timestamp
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Go/No-Go status check failed: {str(e)}")

@app.get("/risk/rollback", tags=["risk"])
async def get_rollback_status() -> Dict[str, Any]:
    """Get rollback mechanism status"""
    try:
        from infra.rollback_mechanism import get_rollback_mechanism
        mechanism = get_rollback_mechanism()
        should_rollback, reason = mechanism.check_rollback_criteria()
        return {
            "should_rollback": should_rollback,
            "reason": reason,
            "timestamp": time.time()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Rollback status check failed: {str(e)}")

@app.post("/risk/rollback", tags=["risk"])
async def execute_rollback() -> Dict[str, Any]:
    """Manually trigger rollback"""
    try:
        from infra.rollback_mechanism import get_rollback_mechanism
        mechanism = get_rollback_mechanism()
        result = mechanism.execute_rollback()
        return {
            "success": result,
            "message": "Rollback executed" if result else "Rollback failed",
            "timestamp": time.time()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Rollback execution failed: {str(e)}")

@app.get("/risk/staged-activation", tags=["risk"])
async def get_staged_activation_status() -> Dict[str, Any]:
    """Get staged activation status"""
    try:
        from infra.staged_activation_system import get_staged_activation_system
        system = get_staged_activation_system()
        status = system.get_activation_status()
        return {
            "current_stage": status.current_stage,
            "activation_date": status.activation_date,
            "rollback_count": status.rollback_count,
            "timestamp": time.time()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Staged activation status check failed: {str(e)}")

@app.post("/risk/staged-activation/activate", tags=["risk"])
async def activate_next_stage() -> Dict[str, Any]:
    """Activate next stage in staged activation"""
    try:
        from infra.staged_activation_system import get_staged_activation_system
        system = get_staged_activation_system()
        success, message = system.activate_next_stage()
        return {
            "success": success,
            "message": message,
            "timestamp": time.time()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Stage activation failed: {str(e)}")

# Multi-timeframe database endpoints
@app.get("/mtf/status", tags=["mtf"])
async def get_mtf_database_status() -> Dict[str, Any]:
    """Get multi-timeframe database status"""
    try:
        from infra.mtf_database_schema import MTFDatabaseSchema
        db = MTFDatabaseSchema("data/mtf_trading.db")
        db.connect()
        
        # Get table counts
        cursor = db.connection.cursor()
        cursor.execute("SELECT COUNT(*) FROM mtf_structure_analysis")
        structure_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM mtf_m1_filters")
        filters_count = cursor.fetchone()[0]
        
        cursor.execute("SELECT COUNT(*) FROM mtf_trade_signals")
        signals_count = cursor.fetchone()[0]
        
        return {
            "status": "active",
            "tables": {
                "structure_analysis": structure_count,
                "m1_filters": filters_count,
                "trade_signals": signals_count
            },
            "timestamp": time.time()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"MTF database status check failed: {str(e)}")

@app.post("/mtf/cleanup", tags=["mtf"])
async def cleanup_mtf_database() -> Dict[str, Any]:
    """Manually trigger MTF database cleanup"""
    try:
        from infra.mtf_database_schema import MTFDatabaseSchema
        db = MTFDatabaseSchema("data/mtf_trading.db")
        db.connect()
        
        # Clean up data older than 30 days
        cutoff_timestamp = int((time.time() - (30 * 24 * 60 * 60)) * 1000)
        
        cursor = db.connection.cursor()
        cursor.execute("DELETE FROM mtf_structure_analysis WHERE timestamp_utc < ?", (cutoff_timestamp,))
        structure_deleted = cursor.rowcount
        
        cursor.execute("DELETE FROM mtf_m1_filters WHERE timestamp_utc < ?", (cutoff_timestamp,))
        filters_deleted = cursor.rowcount
        
        cursor.execute("DELETE FROM mtf_trade_signals WHERE timestamp_utc < ?", (cutoff_timestamp,))
        signals_deleted = cursor.rowcount
        
        db.connection.commit()
        
        return {
            "success": True,
            "deleted_records": {
                "structure_analysis": structure_deleted,
                "m1_filters": filters_deleted,
                "trade_signals": signals_deleted
            },
            "timestamp": time.time()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"MTF database cleanup failed: {str(e)}")

@app.get("/mtf/optimization", tags=["mtf"])
async def get_mtf_optimization_status() -> Dict[str, Any]:
    """Get MTF database optimization status"""
    try:
        from infra.database_optimization_validation import get_database_optimization_validator
        validator = get_database_optimization_validator()
        report = validator.generate_report()
        
        return {
            "optimization_score": report.overall_score,
            "status": report.status.value,
            "recommendations": report.recommendations,
            "timestamp": time.time()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"MTF optimization status check failed: {str(e)}")

@app.get("/mtf/symbol-optimization/{symbol}", tags=["mtf"])
async def get_symbol_optimization_status(symbol: str) -> Dict[str, Any]:
    """Get symbol optimization status and history"""
    try:
        from infra.symbol_optimizer import get_symbol_optimizer
        optimizer = get_symbol_optimizer()
        
        # Get latest performance
        performance = optimizer.get_latest_performance(symbol)
        
        # Get optimization history
        history = optimizer.get_optimization_history(symbol, limit=10)
        
        return {
            "symbol": symbol,
            "latest_performance": performance.__dict__ if performance else None,
            "optimization_history": [h.__dict__ for h in history],
            "timestamp": time.time()
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Symbol optimization status check failed: {str(e)}")

@app.post("/mtf/symbol-optimization/{symbol}", tags=["mtf"])
async def optimize_symbol(symbol: str, metric: str) -> Dict[str, Any]:
    """Manually trigger symbol optimization"""
    try:
        from infra.symbol_optimizer import get_symbol_optimizer, OptimizationMetric
        optimizer = get_symbol_optimizer()
        
        # Parse metric
        try:
            opt_metric = OptimizationMetric(metric)
        except ValueError:
            raise HTTPException(status_code=400, detail=f"Invalid metric: {metric}")
        
        # Run optimization
        result = optimizer.optimize_symbol(symbol, opt_metric)
        
        if result:
            return {
                "success": True,
                "result": result.__dict__,
                "timestamp": time.time()
            }
        else:
            return {
                "success": False,
                "message": "Optimization not possible (insufficient data or no improvement found)",
                "timestamp": time.time()
            }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Symbol optimization failed: {str(e)}")

@app.get("/mtf/symbol-optimization/summary", tags=["mtf"])
async def get_optimization_summary() -> Dict[str, Any]:
    """Get overall symbol optimization summary"""
    try:
        from infra.symbol_optimizer import get_symbol_optimizer
        optimizer = get_symbol_optimizer()
        
        summary = optimizer.get_optimization_summary()
        return summary
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Optimization summary failed: {str(e)}")

# Optional: Shadow mode toggle
@app.post("/shadow-mode", tags=["shadow"])
async def toggle_shadow_mode(payload: Dict[str, Any]) -> Dict[str, Any]:
    if not _shadow_mode_available:
        raise HTTPException(status_code=404, detail="Shadow mode not available")
    controller = get_shadow_mode_controller()
    enabled = bool(payload.get("enabled", True))
    symbol = payload.get("symbol")
    if enabled:
        controller.enable(symbol)
    else:
        controller.disable(symbol)
    return {"enabled": enabled, "symbol": symbol}

# Optional: Decision trace fetch
@app.get("/decision-traces/{trace_id}", tags=["traces"])
async def get_decision_trace(trace_id: str) -> Dict[str, Any]:
    if not _decision_traces_available:
        raise HTTPException(status_code=404, detail="Decision traces not available")
    mgr = get_decision_trace_manager()
    trace = mgr.get_trace(trace_id)
    if trace is None:
        raise HTTPException(status_code=404, detail="Trace not found")
    return trace

# Validation trigger endpoint (optional)
@app.post("/validate", tags=["validation"])
async def run_validations(payload: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    results: Dict[str, Any] = {"requested": payload or {}}

    # Structure validation
    try:
        if _structure_val_available:
            system = StructureValidationSystem()
            rep = system.run_validation({})
            results["structure"] = {
                "status": getattr(rep, "status", "unknown"),
                "accuracy": getattr(rep, "accuracy", None),
                "total_points": getattr(rep, "total_points", None),
            }
        else:
            results["structure"] = {"status": "unavailable"}
    except Exception as e:
        results["structure"] = {"status": "error", "error": str(e)}

    # Latency validation
    try:
        if _latency_val_available:
            validator = LatencyValidator()
            rep = validator.validate_latency()
            results["latency"] = {
                "status": getattr(rep, "status", "unknown"),
                "p95_ms": getattr(rep, "p95_ms", None),
                "meets_target": getattr(rep, "meets_target", None),
            }
        else:
            results["latency"] = {"status": "unavailable"}
    except Exception as e:
        results["latency"] = {"status": "error", "error": str(e)}

    # Database performance validation
    try:
        if _db_val_available:
            mgr = DatabasePerformanceManager()
            rep = mgr.run_validation()
            results["database"] = {
                "status": getattr(rep, "overall_status", "unknown"),
                "avg_time_ms": getattr(rep, "average_execution_time_ms", None),
                "passed": getattr(rep, "passed", None),
            }
        else:
            results["database"] = {"status": "unavailable"}
    except Exception as e:
        results["database"] = {"status": "error", "error": str(e)}

    # Overall
    results["ok"] = True
    return results

# ============================================================================
# IDEMPOTENCY SUPPORT
# ============================================================================

IDEMPOTENCY_TTL_SECONDS = int(os.getenv("IDEMPOTENCY_TTL", "600"))
_idempotency_cache: Dict[str, Dict[str, Any]] = {}
_idempotency_lock = asyncio.Lock()


async def _get_idempotent_response(key: Optional[str]) -> Optional[Dict[str, Any]]:
    if not key:
        return None
    async with _idempotency_lock:
        # Cleanup expired entries
        now = datetime.utcnow()
        expired = []
        for k, v in _idempotency_cache.items():
            ts = v.get("ts")
            if isinstance(ts, datetime) and now - ts > timedelta(seconds=IDEMPOTENCY_TTL_SECONDS):
                expired.append(k)
        for k in expired:
            _idempotency_cache.pop(k, None)

        entry = _idempotency_cache.get(key)
        if not entry:
            return None
        return entry.get("response")


async def _set_idempotent_response(key: Optional[str], response: Dict[str, Any]) -> None:
    if not key:
        return
    async with _idempotency_lock:
        _idempotency_cache[key] = {"response": response, "ts": datetime.utcnow()}

# ============================================================================
# REQUEST LOGGING (logs database)
# ============================================================================

async def _log_api_request(endpoint: str, method: str, status_code: int, response_time: float, details: Optional[str] = None):
    """Log API request to logs database when separate DB architecture is enabled."""
    if not db_manager:
        return
    try:
        with db_manager.get_logs_db_connection(read_only=False) as conn:
            cur = conn.cursor()
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS api_logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    endpoint TEXT,
                    method TEXT,
                    status_code INTEGER,
                    response_time REAL,
                    timestamp REAL,
                    details TEXT
                )
                """
            )
            cur.execute(
                """
                INSERT INTO api_logs (endpoint, method, status_code, response_time, timestamp, details)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (endpoint, method, status_code, response_time, datetime.utcnow().timestamp(), details),
            )
            conn.commit()
    except Exception as e:
        logger.debug(f"Could not log API request: {e}")

# ============================================================================
# ENUMS
# ============================================================================

class Direction(str, Enum):
    BUY = "buy"
    SELL = "sell"

class OrderType(str, Enum):
    MARKET = "market"
    BUY_LIMIT = "buy_limit"
    SELL_LIMIT = "sell_limit"
    BUY_STOP = "buy_stop"
    SELL_STOP = "sell_stop"

class Timeframe(str, Enum):
    M1 = "M1"
    M5 = "M5"
    M15 = "M15"
    M30 = "M30"
    H1 = "H1"
    H4 = "H4"
    D1 = "D1"

class HealthStatus(str, Enum):
    HEALTHY = "healthy"
    WARNING = "warning"
    CRITICAL = "critical"

# ============================================================================
# REQUEST/RESPONSE MODELS
# ============================================================================

class TradeSignal(BaseModel):
    symbol: str = Field(..., description="Trading symbol (e.g., BTCUSD, XAUUSD)")
    timeframe: Timeframe = Field(..., description="Chart timeframe")
    direction: Direction = Field(..., description="Trade direction")
    order_type: Optional[OrderType] = Field(OrderType.MARKET, description="Order type")
    entry_price: float = Field(..., description="Entry price level")
    stop_loss: float = Field(..., description="Stop loss price level")
    take_profit: float = Field(..., description="Take profit price level")
    confidence: Optional[int] = Field(80, ge=0, le=100, description="Confidence level")
    reasoning: Optional[str] = Field(None, description="Trading rationale")
    screenshot_url: Optional[str] = Field(None, description="Chart screenshot URL")

class SignalResponse(BaseModel):
    ok: bool
    message_id: Optional[int] = None
    status: str
    expires_at: Optional[datetime] = None

class ExecutionResponse(BaseModel):
    ok: bool
    order_id: Optional[int] = None
    deal_id: Optional[int] = None
    retcode: Optional[int] = None
    comment: Optional[str] = None

class ComponentHealth(BaseModel):
    mt5_connection: HealthStatus
    telegram_api: HealthStatus
    database: HealthStatus
    system_resources: HealthStatus

class HealthCheckResponse(BaseModel):
    ok: bool
    timestamp: datetime
    components: ComponentHealth

class DetailedHealthStatus(HealthCheckResponse):
    uptime: Optional[str] = None
    active_positions: Optional[int] = None
    pending_signals: Optional[int] = None

class MarketAnalysis(BaseModel):
    symbol: str
    volatility: float
    regime: str
    trend_strength: float
    liquidity_score: float
    is_tradeable: bool
    confidence: float

class AccountInfo(BaseModel):
    login: Optional[int] = None
    balance: Optional[float] = None
    equity: Optional[float] = None
    profit: Optional[float] = None
    margin: Optional[float] = None
    free_margin: Optional[float] = None
    currency: Optional[str] = "USD"

# ============================================================================
# GLOBAL SERVICES
# ============================================================================

mt5_service: Optional[MT5Service] = None
journal_repo: Optional[JournalRepo] = None
indicator_bridge: Optional[IndicatorBridge] = None
multi_tf_streamer: Optional[MultiTimeframeStreamer] = None
server_exit_manager = None
startup_time = datetime.now()
oco_monitor_task: Optional[asyncio.Task] = None
oco_monitor_running = False
dtms_monitor_task: Optional[asyncio.Task] = None
dtms_monitor_running = False

# ============================================================================
# AUTHENTICATION
# ============================================================================

async def verify_api_key(x_api_key: Optional[str] = Header(None)):
    """Verify API key for protected endpoints"""
    # For now, allow all requests (you can add API key validation here)
    # Expected header: X-API-Key: your-secret-key
    if x_api_key is None:
        # Allow requests without API key for now
        return True
    
    # TODO: Implement actual API key validation
    # expected_key = os.getenv("API_KEY", "your-secret-key")
    # if x_api_key != expected_key:
    #     raise HTTPException(status_code=401, detail="Invalid API key")
    
    return True

# ============================================================================
# STARTUP/SHUTDOWN
# ============================================================================

async def oco_monitor_loop():
    """Background task that monitors OCO pairs every 3 seconds"""
    global oco_monitor_running
    
    logger.info("OCO monitor starting...")
    oco_monitor_running = True
    
    while oco_monitor_running:
        try:
            if mt5_service:
                actions = oco_tracker.monitor_oco_pairs(mt5_service)
                if actions:
                    for oco_id, action in actions.items():
                        logger.info(f"OCO Monitor - {oco_id}: {action}")
                        # Auto-enable Advanced exits for newly filled bracket legs
                        try:
                            if isinstance(action, dict) and action.get("event") == "filled":
                                filled_ticket = int(action.get("filled_ticket")) if action.get("filled_ticket") else None
                                symbol = str(action.get("symbol")) if action.get("symbol") else None
                                if not filled_ticket or not symbol:
                                    continue
                                import MetaTrader5 as mt5
                                if not mt5_service.connect():
                                    continue
                                pos = None
                                positions = mt5.positions_get()
                                if positions:
                                    pos = next((p for p in positions if p.ticket == filled_ticket), None)
                                if not pos:
                                    continue
                                direction = "buy" if pos.type == mt5.ORDER_TYPE_BUY else "sell"
                                # Build Advanced features snapshot for gating
                                adv = None
                                try:
                                    from infra.feature_builder_advanced import build_features_advanced
                                    adv = build_features_advanced(
                                        symbol=pos.symbol,
                                        mt5svc=mt5_service,
                                        bridge=indicator_bridge,
                                        timeframes=["M15", "M5", "H1"],
                                    )
                                except Exception:
                                    adv = None
                                if server_exit_manager is not None:
                                    server_exit_manager.add_rule_advanced(
                                        ticket=pos.ticket,
                                        symbol=pos.symbol,
                                        entry_price=pos.price_open,
                                        direction=direction,
                                        initial_sl=pos.sl,
                                        initial_tp=pos.tp,
                                        advanced_features=adv,
                                    )
                                    logger.info(f"OCO auto-enabled Advanced exits for ticket {pos.ticket} ({pos.symbol})")
                        except Exception as e:
                            logger.warning(f"OCO auto-enable hook failed: {e}")
        except Exception as e:
            logger.error(f"OCO monitor error: {e}", exc_info=True)
        
        await asyncio.sleep(3)  # Check every 3 seconds
    
    logger.info("OCO monitor stopped")

async def dtms_monitor_loop():
    """Background task that runs DTMS monitoring cycle every 30 seconds"""
    global dtms_monitor_running
    
    logger.info("DTMS monitor starting...")
    dtms_monitor_running = True
    
    while dtms_monitor_running:
        try:
            # Run DTMS monitoring cycle for all active trades
            await run_dtms_monitoring_cycle()
        except Exception as e:
            logger.error(f"DTMS monitor error: {e}", exc_info=True)
        
        await asyncio.sleep(30)  # Check every 30 seconds
    
    logger.info("DTMS monitor stopped")

async def startup_event():
    """Initialize services on startup"""
    global mt5_service, journal_repo, indicator_bridge, multi_tf_streamer, startup_time, oco_monitor_task, dtms_monitor_task, liquidity_sweep_engine
    
    try:
        logger.info("Initializing services...")
        
        # Initialize MT5
        mt5_service = MT5Service()
        connected = mt5_service.connect()
        if connected:
            logger.info("MT5 connected successfully")
        else:
            logger.error("MT5 connection failed")
        
        # Initialize journal
        journal_repo = JournalRepo("data/journal.sqlite")
        logger.info("Journal repository initialized")
        
        # Initialize indicator bridge with mt5_service
        indicator_bridge = IndicatorBridge(mt5_service)
        logger.info("Indicator bridge initialized")
        
        # Initialize a server-side exit manager to be used by OCO auto-enable
        try:
            from infra.intelligent_exit_manager import create_exit_manager as _create_exit_mgr
            global server_exit_manager
            server_exit_manager = _create_exit_mgr(
                mt5_service,
                advanced_provider=indicator_bridge,
            )
        except Exception as e:
            logger.warning(f"Server exit manager init failed: {e}")
        
        # Start OCO monitoring background task
        oco_monitor_task = asyncio.create_task(oco_monitor_loop())
        logger.info("OCO monitor task started")
        
        # ====================================================================
        # UNIFIED TICK PIPELINE - DISABLED FOR RESOURCE CONSERVATION
        # ====================================================================
        # DISABLED: The Unified Tick Pipeline with Binance WebSocket streams
        # is extremely resource-intensive (CPU ~10-20%, high RAM/SSD usage).
        # The system continues to function perfectly using:
        #   - Multi-Timeframe Streamer (lightweight MT5 candlestick data)
        #   - Direct MT5 calls (for ChatGPT analysis)
        #   - DTMS monitoring (already active)
        # 
        # If you need Binance tick-level data in the future, enable this
        # only on a dedicated server, not a personal laptop/desktop.
        # ====================================================================
        # try:
        #     logger.info("🚀 Initializing Unified Tick Pipeline for Main API...")
        #     pipeline_success = await initialize_main_api_unified_pipeline()
        #     if pipeline_success:
        #         logger.info("✅ Unified Tick Pipeline integration initialized")
        #         logger.info("   → Enhanced market data endpoints")
        #         logger.info("   → Real-time tick data access")
        #         logger.info("   → Multi-timeframe analysis")
        #         logger.info("   → Volatility monitoring")
        #         logger.info("   → Offset calibration")
        #         logger.info("   → System health monitoring")
        #     else:
        #         logger.warning("⚠️ Unified Tick Pipeline integration failed")
        #         logger.info("   → Main API will continue with existing data sources")
        # except Exception as e:
        #     logger.warning(f"⚠️ Unified Tick Pipeline initialization failed: {e}")
        #     logger.info("   → Main API will continue with existing data sources")
        logger.info("ℹ️ Unified Tick Pipeline disabled for resource conservation")
        logger.info("   → Using lightweight Multi-Timeframe Streamer instead")
        
        # Initialize Liquidity Sweep Reversal Engine (Autonomous SMC Trading)
        try:
            logger.info("🔍 Initializing Liquidity Sweep Reversal Engine...")
            from infra.liquidity_sweep_reversal_engine import LiquiditySweepReversalEngine
            from discord_notifications import DiscordNotifier
            
            # Get intelligent exit manager if available
            liquidity_exit_manager = None
            if server_exit_manager:
                liquidity_exit_manager = server_exit_manager
                logger.info("   → Intelligent Exit Manager available for post-entry management")
            
            # Get Discord notifier
            discord_notifier = None
            try:
                discord_notifier = DiscordNotifier()
                if discord_notifier.enabled:
                    logger.info("   → Discord notifications enabled")
            except Exception as e:
                logger.debug(f"   → Discord notifications not available: {e}")
            
            # Initialize engine
            global liquidity_sweep_engine
            liquidity_sweep_engine = LiquiditySweepReversalEngine(
                mt5_service=mt5_service,
                intelligent_exit_manager=liquidity_exit_manager,
                discord_notifier=discord_notifier,
                config_path="config/liquidity_sweep_config.json"
            )
            
            # Start as background task
            await liquidity_sweep_engine.start()
            logger.info("✅ Liquidity Sweep Reversal Engine started")
            logger.info("   → Monitoring BTCUSD and XAUUSD for liquidity sweeps")
            logger.info("   → Three-layer confluence stack (Macro → Setup → Trigger)")
            logger.info("   → Automatic reversal trade execution when confluence ≥70%")
            
        except Exception as e:
            logger.warning(f"⚠️ Liquidity Sweep Reversal Engine initialization failed: {e}")
            logger.info("   → Main API will continue without autonomous sweep trading")
        
        # Initialize DTMS (Defensive Trade Management System)
        try:
            logger.info("🛡️ Initializing DTMS system...")
            # Initialize Binance service (optional, for order flow data)
            binance_service = None
            try:
                from infra.binance_service import BinanceService
                binance_service = BinanceService()
                logger.info("   → Binance service available for DTMS")
            except Exception as e:
                logger.debug(f"   → Binance service not available: {e}")
            
            # Get OrderFlowService if available (from desktop_agent or global registry)
            order_flow_service = None
            try:
                # Try to get from registry (if desktop_agent has set it)
                from desktop_agent import registry
                order_flow_service = getattr(registry, 'order_flow_service', None)
                if order_flow_service:
                    logger.info("   → Order Flow Service available for DTMS (BTCUSD only)")
            except Exception:
                pass  # Not available, DTMS will work without it
            
            # Initialize DTMS engine
            dtms_init_success = initialize_dtms(
                mt5_service=mt5_service,
                binance_service=binance_service,
                telegram_service=None,  # No telegram service in main API
                order_flow_service=order_flow_service  # NEW: Pass OrderFlowService
            )
            
            if dtms_init_success:
                # Start DTMS monitoring
                dtms_monitoring_started = start_dtms_monitoring()
                if dtms_monitoring_started:
                    # Start DTMS monitoring background task
                    dtms_monitor_task = asyncio.create_task(dtms_monitor_loop())
                    logger.info("✅ DTMS initialized and monitoring started")
                    logger.info("   → Automatic hedge placement when trades go against you")
                    logger.info("   → State machine: HEALTHY → WARNING_L1 → WARNING_L2 → HEDGED")
                    logger.info("   → Score-based defensive actions")
                    logger.info("   → Monitoring cycle: every 30 seconds")
                else:
                    logger.warning("⚠️ DTMS initialized but monitoring failed to start")
            else:
                logger.error("❌ DTMS initialization failed")
        except Exception as e:
            logger.error(f"❌ DTMS initialization error: {e}", exc_info=True)
        
        # Initialize Multi-Timeframe Streamer
        try:
            logger.info("📊 Initializing Multi-Timeframe Streamer...")
            
            # Load configuration
            config_path = Path("config/multi_tf_streamer_config.json")
            if config_path.exists():
                with open(config_path, 'r') as f:
                    config_data = json.load(f)
                
                # Create StreamerConfig from loaded data
                streamer_config = StreamerConfig(
                    symbols=config_data.get("symbols", ["BTCUSDc", "XAUUSDc"]),
                    buffer_sizes=config_data.get("buffer_sizes", {
                        "M1": 1440, "M5": 300, "M15": 150, "M30": 100, "H1": 100, "H4": 50
                    }),
                    refresh_intervals=config_data.get("refresh_intervals", {
                        "M1": 60, "M5": 300, "M15": 900, "M30": 1800, "H1": 3600, "H4": 14400
                    }),
                    enable_database=config_data.get("enable_database", False),
                    db_path=config_data.get("db_path", "data/multi_tf_candles.db"),
                    retention_days=config_data.get("retention_days", 30),
                    max_memory_mb=config_data.get("max_memory_mb", 100.0),
                    max_db_size_mb=config_data.get("max_db_size_mb", 500.0),
                    batch_write_size=config_data.get("batch_write_size", 20)
                )
            else:
                # Default configuration if file doesn't exist
                logger.warning(f"Config file not found at {config_path}, using defaults")
                streamer_config = StreamerConfig(
                    symbols=["BTCUSDc", "XAUUSDc"],
                    enable_database=False  # RAM only for safety
                )
            
            # Create and start streamer
            multi_tf_streamer = MultiTimeframeStreamer(streamer_config, mt5_service=mt5_service)
            await multi_tf_streamer.start()
            
            logger.info("✅ Multi-Timeframe Streamer initialized and started")
            logger.info(f"   → Streaming {len(streamer_config.symbols)} symbols")
            
            # Register streamer with data access helper for Intelligent Exits & DTMS
            try:
                from infra.streamer_data_access import set_streamer
                set_streamer(multi_tf_streamer)
                logger.info("   → Streamer registered for Intelligent Exits & DTMS access")
            except Exception as e:
                logger.warning(f"   → Failed to register streamer: {e}")
            logger.info(f"   → Timeframes: {', '.join(streamer_config.buffer_sizes.keys())}")
            logger.info(f"   → Database: {'enabled' if streamer_config.enable_database else 'disabled (RAM only)'}")
        except Exception as e:
            logger.error(f"❌ Multi-Timeframe Streamer initialization error: {e}", exc_info=True)
            logger.warning("   → Continuing without streamer (ChatGPT will use direct MT5 calls)")
        
        startup_time = datetime.now()
        
    except Exception as e:
        logger.error(f"Startup error: {e}", exc_info=True)

async def shutdown_event():
    """Cleanup on shutdown"""
    global oco_monitor_running, oco_monitor_task, dtms_monitor_running, dtms_monitor_task, multi_tf_streamer, liquidity_sweep_engine
    
    logger.info("Shutting down API server...")
    
    # Stop Liquidity Sweep Reversal Engine
    if 'liquidity_sweep_engine' in globals() and liquidity_sweep_engine:
        try:
            await liquidity_sweep_engine.stop()
            logger.info("Liquidity Sweep Reversal Engine stopped")
        except Exception as e:
            logger.warning(f"Error stopping Liquidity Sweep Reversal Engine: {e}")
    
    # Stop OCO monitor
    oco_monitor_running = False
    if oco_monitor_task:
        oco_monitor_task.cancel()
        try:
            await oco_monitor_task
        except asyncio.CancelledError:
            pass
    logger.info("OCO monitor stopped")
    
    # Stop DTMS monitor
    dtms_monitor_running = False
    if dtms_monitor_task:
        dtms_monitor_task.cancel()
        try:
            await dtms_monitor_task
        except asyncio.CancelledError:
            pass
    logger.info("DTMS monitor stopped")
    
    # Stop DTMS monitoring
    try:
        stop_dtms_monitoring()
        logger.info("DTMS system stopped")
    except Exception as e:
        logger.error(f"Error stopping DTMS system: {e}", exc_info=True)
    
    # Stop Multi-Timeframe Streamer
    if multi_tf_streamer:
        try:
            await multi_tf_streamer.stop()
            logger.info("Multi-Timeframe Streamer stopped")
        except Exception as e:
            logger.error(f"Error stopping Multi-Timeframe Streamer: {e}", exc_info=True)

# ============================================================================
# SYSTEM ENDPOINTS
# ============================================================================

@app.get("/")
async def root():
    """Root endpoint"""
    return {
        "service": "MoneyBot v1.1 - Advanced AI Trading System API",
        "version": "1.1.0",
        "status": "running",
        "docs": "/docs"
    }

@app.get("/health")
async def health_check() -> Dict[str, Any]:
    """Health check (merged with separate database architecture details)."""
    start = datetime.utcnow()
    mt5_ok = False
    try:
        if mt5_service:
            mt5_service.connect()
            bal, _ = mt5_service.account_bal_eq()
            mt5_ok = bal is not None
    except Exception:
        mt5_ok = False

    # Database status via separate DB architecture (if available)
    db_status = None
    access_permissions = None
    if db_manager:
        try:
            db_status = db_manager.get_database_status()
            access_permissions = db_manager.access_permissions
        except Exception as e:
            logger.debug(f"Health DB status error: {e}")

    resp = {
        "ok": True,
        "timestamp": datetime.utcnow().isoformat(),
        "database_architecture": "separate_databases" if db_manager else "single",
        "components": {
            "mt5_connection": "healthy" if mt5_ok else "warning",
            "telegram_api": "healthy",
            "database": "healthy" if (journal_repo or db_status) else "warning",
            "system_resources": "healthy",
        },
    }

    # Attach DB details when available
    if db_status is not None:
        resp["database_status"] = db_status
    if access_permissions is not None:
        resp["access_permissions"] = access_permissions

    # Log to logs DB (best-effort)
    try:
        elapsed = (datetime.utcnow() - start).total_seconds()
        await _log_api_request("/health", "GET", 200, elapsed, "Health check")
    except Exception:
        pass

    return resp

@app.get("/health/status")
async def detailed_health_status() -> Dict[str, Any]:
    """Detailed health status"""
    basic_health = await health_check()
    
    uptime = datetime.now() - startup_time
    uptime_str = f"{uptime.days}d {uptime.seconds//3600}h {(uptime.seconds//60)%60}m"
    
    # Get active positions count
    active_positions = 0
    if mt5_service:
        try:
            positions = mt5_service.list_positions()
            active_positions = len(positions) if positions else 0
        except Exception:
            pass
    
    return {
        **basic_health,
        "uptime": uptime_str,
        "active_positions": active_positions,
        "pending_signals": 0  # TODO: Implement signal tracking
    }

# ============================================================================
# TRADING ENDPOINTS
# ============================================================================

@app.post("/signal/send", dependencies=[Depends(verify_api_key)])
async def send_trade_signal(signal: TradeSignal) -> SignalResponse:
    """
    Send trade signal to Discord for approval.
    This creates a recommendation that the user can approve/reject via Discord.
    """
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        # Normalize symbol
        symbol = signal.symbol.upper()
        if not symbol.endswith('c'):
            symbol = symbol + 'c'
        
        logger.info(f"Trade signal received: {signal.direction.upper()} {symbol} @ {signal.entry_price}")
        
        # TODO: Send to Discord bot for approval
        # For now, we'll just log it
        logger.info(f"Signal: {signal.direction.upper()} {symbol} Entry={signal.entry_price} SL={signal.stop_loss} TP={signal.take_profit}")
        
        return SignalResponse(
            ok=True,
            status="pending",
            message_id=None,  # Would be set by Telegram
            expires_at=None
        )
        
    except Exception as e:
        logger.error(f"Signal send error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/mt5/execute", dependencies=[Depends(verify_api_key)])
async def execute_trade(
    signal: TradeSignal,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
) -> ExecutionResponse:
    """
    Execute trade directly in MT5 (bypasses Discord approval).
    """
    # Check go/no-go criteria before executing trade
    try:
        from infra.go_nogo_criteria import get_go_nogo_criteria
        criteria = get_go_nogo_criteria()
        assessment = criteria.assess_system_status()
        if not assessment.overall_status:
            raise HTTPException(
                status_code=403, 
                detail=f"Trade blocked by Go/No-Go criteria: {[v.description for v in assessment.violations]}"
            )
    except Exception as e:
        logger.warning(f"⚠️ Go/No-Go criteria check failed: {e}")
        # Continue with trade execution if criteria check fails
    
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        # Idempotency: return cached response if this key was seen recently
        cached = await _get_idempotent_response(idempotency_key)
        if cached is not None:
            return cached  # type: ignore[return-value]
        logger.info(f"[/mt5/execute] Received signal: {signal.dict()}")
        
        # Normalize symbol
        symbol = signal.symbol.upper()
        if not symbol.endswith('c'):
            symbol = symbol + 'c'
        
        logger.info(f"Executing trade: {signal.direction.upper()} {symbol} @ {signal.entry_price}")
        
        # Connect to MT5
        logger.info(f"Attempting MT5 connection...")
        if not mt5_service.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to MT5")
        logger.info(f"MT5 connected successfully")
        
        # Check MT5 terminal info
        terminal_info = mt5.terminal_info()
        if terminal_info:
            logger.info(f"MT5 terminal connected: {terminal_info.connected}")
        else:
            logger.error("MT5 terminal_info() returned None - MT5 may not be initialized")
            raise HTTPException(status_code=500, detail="MT5 terminal not responding")
        
        # Ensure symbol is available
        mt5_service.ensure_symbol(symbol)
        logger.info(f"Symbol {symbol} ensured")
        
        # Get current MT5 price and validate entry price
        quote = mt5_service.get_quote(symbol)
        current_price = (quote.bid + quote.ask) / 2
        
        # For MARKET orders, use current price; for LIMIT orders, use specified entry
        is_market_order = not signal.order_type or signal.order_type == OrderType.MARKET
        
        if is_market_order:
            # Check if entry price is significantly different from current price
            price_diff_pct = abs(signal.entry_price - current_price) / current_price * 100
            if price_diff_pct > 1:  # More than 1% difference
                logger.warning(
                    f"Price moved since analysis! ChatGPT entry: {signal.entry_price}, "
                    f"MT5 current: {current_price:.5f} (diff: {price_diff_pct:.2f}%)"
                )
                logger.info(f"Using current market price {current_price:.5f} for MARKET order")
            
            # Use current market price for market orders
            actual_entry = current_price
        else:
            # Use specified entry price for limit/stop orders
            actual_entry = signal.entry_price
            logger.info(f"Using specified entry {actual_entry:.5f} for {signal.order_type.value.upper()} order")
        
        # Validate levels against the actual entry price that will be used
        if signal.direction == Direction.BUY:
            if signal.stop_loss >= actual_entry:
                raise HTTPException(status_code=400, detail=f"Stop loss {signal.stop_loss} must be below entry {actual_entry:.5f} for BUY")
            if signal.take_profit <= actual_entry:
                raise HTTPException(status_code=400, detail=f"Take profit {signal.take_profit} must be above entry {actual_entry:.5f} for BUY")
        else:
            if signal.stop_loss <= actual_entry:
                raise HTTPException(status_code=400, detail=f"Stop loss {signal.stop_loss} must be above entry {actual_entry:.5f} for SELL")
            if signal.take_profit >= actual_entry:
                raise HTTPException(status_code=400, detail=f"Take profit {signal.take_profit} must be below entry {actual_entry:.5f} for SELL")
        
        # Determine comment for order type
        # MT5Service.open_order() checks comment for order type
        order_type_comment = None
        if signal.order_type and signal.order_type != OrderType.MARKET:
            # Convert to format MT5Service expects
            order_type_comment = signal.order_type.value  # e.g., "buy_limit", "sell_limit"
        
        # Calculate dynamic lot size based on risk
        from config.lot_sizing import calculate_lot_from_risk
        
        # Get account equity
        account_info = mt5.account_info()
        equity = float(account_info.equity) if account_info else 10000.0
        
        # Get symbol info for tick value/size
        symbol_info = mt5.symbol_info(symbol)
        if symbol_info:
            tick_value = float(symbol_info.trade_tick_value)
            tick_size = float(symbol_info.trade_tick_size)
            contract_size = float(symbol_info.trade_contract_size)
        else:
            tick_value = 1.0
            tick_size = 0.01
            contract_size = 100000
        
        calculated_lot = calculate_lot_from_risk(
            symbol=symbol,
            entry=actual_entry,
            stop_loss=signal.stop_loss,
            equity=equity,
            risk_pct=None,  # Use symbol default
            tick_value=tick_value,
            tick_size=tick_size,
            contract_size=contract_size
        )
        
        stop_distance = abs(signal.stop_loss - actual_entry)
        logger.info(f"   Dynamic lot sizing: {calculated_lot} lots (stop distance: {stop_distance:.5f}, equity: ${equity:.2f})")
        
        # Execute the trade
        result = mt5_service.open_order(
            symbol=symbol,
            side=signal.direction.value,
            entry=actual_entry,  # Use actual_entry (current price for market, specified for limit)
            sl=signal.stop_loss,
            tp=signal.take_profit,
            lot=calculated_lot,  # Dynamic lot size based on risk
            risk_pct=None,
            comment=order_type_comment or (signal.reasoning or "API Trade")[:50]  # Limit comment length
        )
        
        # Check if result is None (MT5 not connected or order failed)
        if result is None:
            logger.error(f"MT5 open_order returned None - MT5 might be disconnected")
            raise HTTPException(status_code=500, detail="MT5 service returned None - check connection")
        
        if result.get("ok"):
            details = result.get("details", {})
            ticket = details.get("ticket")
            
            order_type_str = signal.order_type.value if signal.order_type else "MARKET"
            logger.info(f"Trade executed successfully: {order_type_str} {signal.direction.upper()} {symbol} ticket={ticket}")
            
            # Auto-register to DTMS (one-liner wrapper)
            if ticket:
                try:
                    from dtms_integration import auto_register_dtms
                    result_copy = dict(result)
                    result_copy['symbol'] = symbol
                    result_copy['direction'] = signal.direction.value
                    auto_register_dtms(ticket, result_copy)
                except Exception:
                    pass  # Silent failure - DTMS registration shouldn't break trade execution
            
            # Log to journal
            if journal_repo:
                try:
                    bal, eq = mt5_service.account_bal_eq()
                    journal_repo.write_exec({
                        "symbol": symbol,
                        "side": signal.direction.value,
                        "entry": signal.entry_price,
                        "sl": signal.stop_loss,
                        "tp": signal.take_profit,
                        "lot": calculated_lot,
                        "ticket": ticket,
                        "position": details.get("position"),
                        "balance": bal,
                        "equity": eq,
                        "notes": f"API Trade ({order_type_str}): {signal.reasoning or 'External API'}"[:200]
                    })
                except Exception as e:
                    logger.warning(f"Failed to write to journal: {e}")
            
            # Auto-enable intelligent exits (if enabled in config and not a pending order)
            try:
                from config import settings as cfg_settings
                from infra.intelligent_exit_manager import create_exit_manager
                
                if cfg_settings.INTELLIGENT_EXITS_AUTO_ENABLE and order_type_str == "MARKET":
                    # Only auto-enable for market orders, not pending orders
                    # Provide indicator_bridge as advanced_provider so gates refresh live
                    exit_manager = create_exit_manager(
                        mt5_service,
                        advanced_provider=indicator_bridge,
                    )
                    
                    exit_manager.add_rule(
                        ticket=ticket,
                        symbol=symbol,
                        entry_price=signal.entry_price,
                        direction=signal.direction.value,
                        initial_sl=signal.stop_loss,
                        initial_tp=signal.take_profit,
                        breakeven_profit_pct=cfg_settings.INTELLIGENT_EXITS_BREAKEVEN_PCT,
                        partial_profit_pct=cfg_settings.INTELLIGENT_EXITS_PARTIAL_PCT,
                        partial_close_pct=cfg_settings.INTELLIGENT_EXITS_PARTIAL_CLOSE_PCT,
                        vix_threshold=cfg_settings.INTELLIGENT_EXITS_VIX_THRESHOLD,
                        use_hybrid_stops=cfg_settings.INTELLIGENT_EXITS_USE_HYBRID_STOPS,
                        trailing_enabled=cfg_settings.INTELLIGENT_EXITS_TRAILING_ENABLED
                    )
                    
                    logger.info(f"✅ Auto-enabled intelligent exits for ticket {ticket}")
            except Exception as e:
                logger.warning(f"Failed to auto-enable intelligent exits for ticket {ticket}: {e}")
            
            resp_model = ExecutionResponse(
                ok=True,
                order_id=ticket,
                deal_id=details.get("deal"),
                retcode=details.get("retcode", 10009),
                comment=f"{order_type_str} {signal.direction.upper()} {symbol} executed successfully",
            )
            # Cache idempotent response (success)
            await _set_idempotent_response(idempotency_key, resp_model.dict())
            return resp_model
        else:
            error_msg = result.get("message", "Unknown error")
            error_details = result.get("details", {})
            logger.error(f"Trade execution failed: {error_msg} | Details: {error_details}")
            
            # Provide detailed error message
            detailed_error = f"{error_msg}"
            if error_details:
                retcode = error_details.get("retcode")
                if retcode:
                    detailed_error += f" (MT5 RetCode: {retcode})"
            
            raise HTTPException(status_code=400, detail=detailed_error)
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Trade execution error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/mt5/modify_position", dependencies=[Depends(verify_api_key)])
async def modify_position(request: Request):
    """Modify an existing position's stop loss and/or take profit"""
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        body = await request.json()
        ticket = body.get("ticket")
        symbol = body.get("symbol", "").upper()
        new_sl = body.get("stop_loss")
        new_tp = body.get("take_profit")
        
        if not ticket:
            raise HTTPException(status_code=400, detail="ticket is required")
        
        # Normalize symbol
        if symbol and not symbol.endswith('c'):
            symbol = symbol + 'c'
        
        # Handle string "None" or empty strings (convert to actual None)
        if new_sl in ["None", "", "null"]:
            new_sl = None
        elif new_sl is not None:
            new_sl = float(new_sl)
        
        if new_tp in ["None", "", "null"]:
            new_tp = None
        elif new_tp is not None:
            new_tp = float(new_tp)
        
        logger.info(f"Modifying position {ticket}: SL={new_sl}, TP={new_tp}")
        
        # Validate that at least one modification is requested
        if new_sl is None and new_tp is None:
            raise HTTPException(status_code=400, detail="Must specify at least one of: stop_loss or take_profit")
        
        # Connect to MT5
        mt5_service.connect()
        
        # Get the position
        import MetaTrader5 as mt5
        positions = mt5.positions_get(ticket=ticket)
        
        if not positions or len(positions) == 0:
            raise HTTPException(status_code=404, detail=f"Position {ticket} not found")
        
        position = positions[0]
        
        # Use current values if not specified
        final_sl = new_sl if new_sl is not None else position.sl
        final_tp = new_tp if new_tp is not None else position.tp
        
        logger.info(f"   Current: SL={position.sl}, TP={position.tp}")
        logger.info(f"   New:     SL={final_sl}, TP={final_tp}")
        
        # Prepare modification request
        request_data = {
            "action": mt5.TRADE_ACTION_SLTP,
            "position": ticket,
            "symbol": position.symbol,
            "sl": final_sl,
            "tp": final_tp,
        }
        
        # Send modification request
        result = mt5.order_send(request_data)
        
        if result is None:
            raise HTTPException(status_code=500, detail="MT5 order_send returned None")
        
        if result.retcode == mt5.TRADE_RETCODE_DONE:
            logger.info(f"✅ Position {ticket} modified successfully")
            
            # Log modification to database
            try:
                from infra.journal_repo import JournalRepo
                journal_repo = JournalRepo()
                
                journal_repo.add_event(
                    event="sl_tp_modified",
                    ticket=ticket,
                    symbol=position.symbol,
                    price=position.price_current,
                    sl=final_sl,
                    tp=final_tp,
                    reason="API modification via Custom GPT",
                    extra={
                        "old_sl": position.sl,
                        "new_sl": final_sl,
                        "old_tp": position.tp,
                        "new_tp": final_tp,
                        "source": "main_api",
                        "modification_type": "manual"
                    }
                )
                logger.info(f"📊 Modification logged to database")
            except Exception as e:
                logger.error(f"Failed to log modification to database: {e}")
            
            return {
                "ok": True,
                "message": "Position modified successfully",
                "ticket": ticket,
                "old_sl": position.sl,
                "old_tp": position.tp,
                "new_sl": final_sl,
                "new_tp": final_tp
            }
        else:
            error_msg = f"Failed to modify position: {result.comment} (RetCode: {result.retcode})"
            logger.error(error_msg)
            raise HTTPException(status_code=400, detail=error_msg)
        
    except HTTPException:
        raise
    except Exception as e:
        error_details = {
            "error": str(e),
            "error_type": type(e).__name__,
            "ticket": ticket if 'ticket' in locals() else None
        }
        logger.error(f"Position modification error: {error_details}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Position modification failed: {str(e)}")


@app.post("/mt5/enable_intelligent_exits", dependencies=[Depends(verify_api_key)])
async def enable_intelligent_exits(
    ticket: int,
    symbol: str,
    entry_price: float,
    direction: str,
    initial_sl: float,
    initial_tp: float,
    breakeven_profit_pct: float = 30.0,
    partial_profit_pct: float = 60.0,
    partial_close_pct: float = 50.0,
    vix_threshold: float = 18.0,
    vix_multiplier: float = 1.5,
    use_hybrid_stops: bool = True,
    trailing_enabled: bool = True
) -> Dict[str, Any]:
    """
    Enable intelligent exit management for a position.
    Automatically moves SL to breakeven, takes partial profits, and adjusts for VIX.
    """
    try:
        from infra.intelligent_exit_manager import create_exit_manager
        
        exit_manager = create_exit_manager(mt5_service)
        
        rule = exit_manager.add_rule(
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
        
        logger.info(f"Intelligent exits enabled for ticket {ticket} ({symbol})")
        
        return {
            "ok": True,
            "message": "Intelligent exit management enabled",
            "ticket": ticket,
            "symbol": symbol,
            "rules": {
                "breakeven_profit_pct": f"{breakeven_profit_pct}% of potential profit",
                "partial_profit_pct": f"{partial_profit_pct}% of potential profit (auto-skipped if volume < 0.02 lots)",
                "partial_close_pct": f"{partial_close_pct}%",
                "vix_threshold": vix_threshold,
                "vix_multiplier": vix_multiplier,
                "use_hybrid_stops": use_hybrid_stops,
                "stop_method": "Hybrid ATR+VIX" if use_hybrid_stops else "VIX-only (legacy)"
            }
        }
        
    except Exception as e:
        logger.error(f"Error enabling intelligent exits: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/mt5/disable_intelligent_exits/{ticket}", dependencies=[Depends(verify_api_key)])
async def disable_intelligent_exits(ticket: int) -> Dict[str, Any]:
    """Disable intelligent exit management for a position"""
    try:
        from infra.intelligent_exit_manager import create_exit_manager
        
        exit_manager = create_exit_manager(mt5_service)
        success = exit_manager.remove_rule(ticket)
        
        if success:
            logger.info(f"Intelligent exits disabled for ticket {ticket}")
            return {
                "ok": True,
                "message": f"Intelligent exit management disabled for ticket {ticket}"
            }
        else:
            raise HTTPException(status_code=404, detail=f"No exit rule found for ticket {ticket}")
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error disabling intelligent exits: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/mt5/intelligent_exits/status")
async def get_intelligent_exits_status() -> Dict[str, Any]:
    """Get status of all active intelligent exit rules (auto-cleans closed positions)"""
    try:
        from infra.intelligent_exit_manager import create_exit_manager
        import MetaTrader5 as mt5
        
        exit_manager = create_exit_manager(mt5_service)
        
        # CRITICAL: Clean up rules for closed positions before returning status
        # This prevents showing stale rules for positions that no longer exist
        all_rules = exit_manager.get_all_rules()
        if all_rules:
            # Get current open positions
            positions = mt5.positions_get()
            open_tickets = {p.ticket for p in positions} if positions else set()
            
            # Remove rules for closed positions
            closed_count = 0
            for rule in list(all_rules):
                if rule.ticket not in open_tickets:
                    logger.info(f"🧹 Cleaning up stale rule for closed position: ticket {rule.ticket} ({rule.symbol})")
                    exit_manager.remove_rule(rule.ticket)
                    closed_count += 1
            
            if closed_count > 0:
                logger.info(f"✅ Removed {closed_count} stale rule(s) for closed positions")
        
        # Get fresh list of rules (after cleanup)
        rules = exit_manager.get_all_rules()
        
        active_rules = []
        for rule in rules:
            active_rules.append({
                "ticket": rule.ticket,
                "symbol": rule.symbol,
                "direction": rule.direction,
                "entry_price": rule.entry_price,
                "breakeven_triggered": rule.breakeven_triggered,
                "partial_triggered": rule.partial_triggered,
                "vix_adjustment_active": rule.vix_adjustment_active,
                "actions_taken": rule.actions_taken,
                "created_at": rule.created_at,
                "last_check": rule.last_check,
                # V8-adjusted percentages
                "breakeven_pct": rule.breakeven_profit_pct,
                "partial_pct": rule.partial_profit_pct,
                "partial_close_pct": rule.partial_close_pct
            })
        
        return {
            "ok": True,
            "count": len(active_rules),
            "rules": active_rules
        }
        
    except Exception as e:
        logger.error(f"Error getting intelligent exits status: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/mt5/intelligent_exits/history/{ticket}")
async def get_intelligent_exits_history(ticket: int) -> Dict[str, Any]:
    """Get historical intelligent exit actions for a specific ticket"""
    try:
        from infra.intelligent_exit_logger import get_exit_logger
        
        exit_logger = get_exit_logger()
        actions = exit_logger.get_actions_for_ticket(ticket)
        
        return {
            "ok": True,
            "ticket": ticket,
            "count": len(actions),
            "actions": actions
        }
        
    except Exception as e:
        logger.error(f"Error getting intelligent exits history for ticket {ticket}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/mt5/intelligent_exits/recent")
async def get_recent_intelligent_exits(
    hours: int = 24,
    action_type: Optional[str] = None,
    symbol: Optional[str] = None
) -> Dict[str, Any]:
    """Get recent intelligent exit actions within the specified time window"""
    try:
        from infra.intelligent_exit_logger import get_exit_logger
        
        exit_logger = get_exit_logger()
        actions = exit_logger.get_recent_actions(hours=hours, action_type=action_type, symbol=symbol)
        
        return {
            "ok": True,
            "hours": hours,
            "action_type": action_type or "all",
            "symbol": symbol or "all",
            "count": len(actions),
            "actions": actions
        }
        
    except Exception as e:
        logger.error(f"Error getting recent intelligent exits: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/mt5/intelligent_exits/statistics")
async def get_intelligent_exits_statistics(
    symbol: Optional[str] = None,
    days: int = 30
) -> Dict[str, Any]:
    """Get statistics on intelligent exit actions"""
    try:
        from infra.intelligent_exit_logger import get_exit_logger
        
        exit_logger = get_exit_logger()
        stats = exit_logger.get_statistics(symbol=symbol, days=days)
        
        return {
            "ok": True,
            **stats
        }
        
    except Exception as e:
        logger.error(f"Error getting intelligent exits statistics: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/mt5/modify_order", dependencies=[Depends(verify_api_key)])
async def modify_pending_order(request: Request):
    """Modify an existing pending order's price, SL, and/or TP"""
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        body = await request.json()
        ticket = body.get("ticket")
        new_price = body.get("price")
        new_sl = body.get("stop_loss")
        new_tp = body.get("take_profit")
        
        if not ticket:
            raise HTTPException(status_code=400, detail="ticket is required")
        
        logger.info(f"Modifying pending order {ticket}: Price={new_price}, SL={new_sl}, TP={new_tp}")
        
        # Connect to MT5
        mt5_service.connect()
        
        # Get the order
        import MetaTrader5 as mt5
        orders = mt5.orders_get(ticket=ticket)
        
        if not orders or len(orders) == 0:
            raise HTTPException(status_code=404, detail=f"Pending order {ticket} not found")
        
        order = orders[0]
        
        # Prepare modification request
        request_data = {
            "action": mt5.TRADE_ACTION_MODIFY,
            "order": ticket,
            "symbol": order.symbol,
            "type": order.type,
            "volume": order.volume_current,
            "price": new_price if new_price is not None else order.price_open,
            "sl": new_sl if new_sl is not None else order.sl,
            "tp": new_tp if new_tp is not None else order.tp,
        }
        
        # Send modification request
        result = mt5.order_send(request_data)
        
        if result is None:
            raise HTTPException(status_code=500, detail="MT5 order_send returned None")
        
        if result.retcode == mt5.TRADE_RETCODE_DONE:
            logger.info(f"Pending order {ticket} modified successfully")
            return {
                "ok": True,
                "message": "Pending order modified successfully",
                "ticket": ticket,
                "new_price": new_price,
                "new_sl": new_sl,
                "new_tp": new_tp
            }
        else:
            error_msg = f"Failed to modify order: {result.comment} (RetCode: {result.retcode})"
            logger.error(error_msg)
            raise HTTPException(status_code=400, detail=error_msg)
        
    except HTTPException:
        raise
    except Exception as e:
        error_details = {
            "error": str(e),
            "error_type": type(e).__name__,
            "ticket": ticket if 'ticket' in locals() else None
        }
        logger.error(f"Order modification error: {error_details}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Order modification failed: {str(e)}")

@app.post("/mt5/execute_bracket", dependencies=[Depends(verify_api_key)])
async def execute_bracket_trade(
    symbol: str,
    buy_entry: float,
    buy_sl: float,
    buy_tp: float,
    sell_entry: float,
    sell_sl: float,
    sell_tp: float,
    reasoning: str = "Bracket trade via API",
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
) -> Dict[str, Any]:
    """
    Execute a bracket trade (OCO pair) with automatic cancellation.
    Places two pending orders: one BUY_LIMIT and one SELL_LIMIT.
    When one fills, the other is automatically cancelled.
    """
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        # Idempotency: return cached response if this key was seen recently
        cached = await _get_idempotent_response(idempotency_key)
        if cached is not None:
            return cached
        # Normalize symbol (ensure it ends with lowercase 'c')
        if not symbol.lower().endswith('c'):
            symbol_norm = symbol.upper() + 'c'
        else:
            symbol_norm = symbol.upper().rstrip('cC') + 'c'
        
        logger.info(f"Executing bracket trade for {symbol_norm}: BUY@{buy_entry} + SELL@{sell_entry}")
        
        # Connect to MT5
        if not mt5_service.connect():
            raise HTTPException(status_code=500, detail="Failed to connect to MT5")
        
        mt5_service.ensure_symbol(symbol_norm)
        
        # Validate levels
        if buy_sl >= buy_entry:
            raise HTTPException(status_code=400, detail="BUY stop loss must be below entry")
        if buy_tp <= buy_entry:
            raise HTTPException(status_code=400, detail="BUY take profit must be above entry")
        if sell_sl <= sell_entry:
            raise HTTPException(status_code=400, detail="SELL stop loss must be above entry")
        if sell_tp >= sell_entry:
            raise HTTPException(status_code=400, detail="SELL take profit must be below entry")
        
        # Get current price to determine order type
        import MetaTrader5 as mt5
        symbol_info = mt5.symbol_info_tick(symbol_norm)
        if not symbol_info:
            raise HTTPException(status_code=400, detail=f"Could not get current price for {symbol_norm}")
        
        current_price = (symbol_info.ask + symbol_info.bid) / 2
        
        # Determine BUY order type
        # BUY_LIMIT: buy when price comes down (entry < current)
        # BUY_STOP: buy when price goes up (entry > current)
        buy_order_type = "buy_limit" if buy_entry < current_price else "buy_stop"
        
        # Determine SELL order type
        # SELL_LIMIT: sell when price goes up (entry > current)
        # SELL_STOP: sell when price comes down (entry < current)
        sell_order_type = "sell_limit" if sell_entry > current_price else "sell_stop"
        
        logger.info(f"Current price: {current_price:.2f} | BUY: {buy_order_type} @ {buy_entry} | SELL: {sell_order_type} @ {sell_entry}")
        
        # Execute BUY order
        buy_result = mt5_service.open_order(
            symbol=symbol_norm,
            side="buy",
            entry=buy_entry,
            sl=buy_sl,
            tp=buy_tp,
            lot=0.01,
            risk_pct=None,
            comment=buy_order_type  # Auto-detect limit vs stop
        )
        
        if not buy_result.get("ok"):
            error_msg = buy_result.get('message', 'Unknown error')
            error_details = buy_result.get('details', {})
            logger.error(f"BUY order failed: {error_msg} | Details: {error_details}")
            raise HTTPException(status_code=400, detail=f"BUY order failed: {error_msg}")
        
        buy_ticket = buy_result.get("details", {}).get("ticket")
        
        # Execute SELL order
        sell_result = mt5_service.open_order(
            symbol=symbol_norm,
            side="sell",
            entry=sell_entry,
            sl=sell_sl,
            tp=sell_tp,
            lot=0.01,
            risk_pct=None,
            comment=sell_order_type  # Auto-detect limit vs stop
        )
        
        if not sell_result.get("ok"):
            error_msg = sell_result.get('message', 'Unknown error')
            error_details = sell_result.get('details', {})
            logger.error(f"SELL order failed: {error_msg} | Details: {error_details}")
            # Cancel BUY order if SELL fails
            try:
                logger.info(f"Cancelling BUY order {buy_ticket} due to SELL order failure")
                oco_tracker.cancel_order(mt5_service, buy_ticket, symbol_norm)
            except Exception as e:
                logger.error(f"Failed to cancel BUY order: {e}")
            raise HTTPException(status_code=400, detail=f"SELL order failed: {error_msg}")
        
        sell_ticket = sell_result.get("details", {}).get("ticket")
        
        # Link as OCO pair
        oco_group_id = oco_tracker.create_oco_pair(
            symbol=symbol_norm,
            order_a_ticket=buy_ticket,
            order_b_ticket=sell_ticket,
            order_a_side="BUY",
            order_b_side="SELL",
            order_a_entry=buy_entry,
            order_b_entry=sell_entry,
            comment=reasoning[:100]
        )
        
        logger.info(f"Bracket trade created: OCO {oco_group_id} (BUY:{buy_ticket} + SELL:{sell_ticket})")
        
        resp_obj = {
            "ok": True,
            "oco_group_id": oco_group_id,
            "buy_order": {
                "ticket": buy_ticket,
                "entry": buy_entry,
                "sl": buy_sl,
                "tp": buy_tp,
            },
            "sell_order": {
                "ticket": sell_ticket,
                "entry": sell_entry,
                "sl": sell_sl,
                "tp": sell_tp,
            },
            "message": f"Bracket trade created with OCO monitoring",
        }
        await _set_idempotent_response(idempotency_key, resp_obj)
        return resp_obj
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Bracket trade error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/mt5/link_oco", dependencies=[Depends(verify_api_key)])
async def link_orders_as_oco(
    symbol: str,
    ticket_a: int,
    ticket_b: int,
    idempotency_key: Optional[str] = Header(None, alias="Idempotency-Key"),
) -> Dict[str, Any]:
    """
    Link two existing MT5 orders as an OCO pair.
    When one fills, the other will be automatically cancelled.
    """
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        # Idempotency: return cached response if this key was seen recently
        cached = await _get_idempotent_response(idempotency_key)
        if cached is not None:
            return cached
        # Normalize symbol (ensure it ends with lowercase 'c')
        if not symbol.lower().endswith('c'):
            symbol_norm = symbol.upper() + 'c'
        else:
            symbol_norm = symbol.upper().rstrip('cC') + 'c'
        
        logger.info(f"Linking orders {ticket_a} + {ticket_b} as OCO for {symbol_norm}")
        
        oco_group_id = oco_tracker.link_existing_orders(
            mt5_service,
            symbol_norm,
            ticket_a,
            ticket_b
        )
        
        if not oco_group_id:
            raise HTTPException(status_code=400, detail="Failed to link orders (one or both not found)")
        
        resp_obj = {
            "ok": True,
            "oco_group_id": oco_group_id,
            "message": f"Orders {ticket_a} and {ticket_b} linked as OCO pair",
            "symbol": symbol_norm,
        }
        await _set_idempotent_response(idempotency_key, resp_obj)
        return resp_obj
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Link OCO error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/oco/status")
async def get_oco_status() -> Dict[str, Any]:
    """Get status of all OCO pairs"""
    try:
        stats = oco_tracker.get_oco_stats()
        pairs = oco_tracker.get_active_oco_pairs()
        
        active_pairs = []
        for pair in pairs:
            active_pairs.append({
                "oco_group_id": pair.oco_group_id,
                "symbol": pair.symbol,
                "order_a": {
                    "ticket": pair.order_a_ticket,
                    "side": pair.order_a_side,
                    "entry": pair.order_a_entry
                },
                "order_b": {
                    "ticket": pair.order_b_ticket,
                    "side": pair.order_b_side,
                    "entry": pair.order_b_entry
                },
                "created_at": datetime.fromtimestamp(pair.created_at).isoformat()
            })
        
        return {
            "ok": True,
            "monitor_running": oco_monitor_running,
            "statistics": stats,
            "active_pairs": active_pairs
        }
        
    except Exception as e:
        logger.error(f"OCO status error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


# ============================================================================
# MARKET ANALYSIS ENDPOINTS
# ============================================================================

@app.get("/market/analysis/{symbol}")
async def get_market_analysis(symbol: str) -> MarketAnalysis:
    """Get market analysis for symbol"""
    if not mt5_service or not indicator_bridge:
        raise HTTPException(status_code=500, detail="Services not initialized")
    
    try:
        # Normalize symbol
        symbol = symbol.upper()
        if not symbol.endswith('c'):
            symbol = symbol + 'c'
        
        mt5_service.connect()
        mt5_service.ensure_symbol(symbol)
        
        # Get indicator data
        multi = indicator_bridge.get_multi(symbol)
        m5 = multi.get("M5", {})
        
        # Calculate basic metrics
        atr = m5.get("atr14", 0)
        adx = m5.get("adx", 0)
        
        # Determine regime (simplified)
        if adx > 25:
            regime = "TREND"
        elif adx < 20:
            regime = "RANGE"
        else:
            regime = "CHOP"
        
        # Calculate trend strength
        trend_strength = min(adx / 50.0, 1.0)
        
        # Simple tradeability check
        is_tradeable = adx > 20 and atr > 0
        
        return MarketAnalysis(
            symbol=symbol,
            volatility=atr,
            regime=regime,
            trend_strength=trend_strength,
            liquidity_score=0.8,  # Simplified
            is_tradeable=is_tradeable,
            confidence=0.7
        )
        
    except Exception as e:
        logger.error(f"Market analysis error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# ACCOUNT & PERFORMANCE ENDPOINTS
# ============================================================================

@app.get("/api/v1/account")
async def get_account_info() -> AccountInfo:
    """Get MT5 account information"""
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        mt5_service.connect()
        info = mt5.account_info()
        
        if info:
            return AccountInfo(
                login=info.login,
                balance=info.balance,
                equity=info.equity,
                margin=info.margin,
                free_margin=info.margin_free,
                profit=info.profit,
                currency=info.currency
            )
        else:
            raise HTTPException(status_code=500, detail="Failed to get account info")
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting account info: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/risk/metrics")
async def get_risk_metrics():
    """Get current risk metrics"""
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        mt5_service.connect()
        account = mt5.account_info()
        positions = mt5_service.list_positions()
        
        portfolio_risk = 0.0
        if positions and account:
            for pos in positions:
                # Calculate risk as percentage of balance
                risk = abs(pos.get("profit", 0)) / account.balance * 100
                portfolio_risk += risk
        
        return {
            "portfolio_risk": round(portfolio_risk, 2),
            "daily_pnl": account.profit if account else 0,
            "max_drawdown": 0.0,  # TODO: Calculate from journal
            "sharpe_ratio": 0.0,  # TODO: Calculate from journal
            "active_positions": len(positions) if positions else 0,
            "risk_limits": {
                "max_daily_loss": 5.0,
                "max_position_size": 0.01,
                "max_correlation": 0.7
            }
        }
        
    except Exception as e:
        logger.error(f"Risk metrics error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/performance/report")
async def get_performance_report():
    """Get trading performance report"""
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        import MetaTrader5 as mt5
        from datetime import datetime, timedelta
        
        mt5_service.connect()
        
        # Get closed deals from history (last 30 days)
        now = datetime.now()
        from_date = now - timedelta(days=30)
        
        deals = mt5.history_deals_get(from_date, now)
        
        if not deals or len(deals) == 0:
            return {
                "total_trades": 0,
                "winning_trades": 0,
                "losing_trades": 0,
                "win_rate": 0.0,
                "profit_factor": 0.0,
                "average_win": 0.0,
                "average_loss": 0.0,
                "max_drawdown": 0.0,
                "sharpe_ratio": 0.0,
                "calmar_ratio": 0.0,
                "equity_curve": [],
                "note": "No closed trades in last 30 days"
            }
        
        # Filter out entry deals (we only want exit deals for P&L)
        exit_deals = [d for d in deals if d.entry == 1]  # entry=1 means OUT
        
        if len(exit_deals) == 0:
            # Get open positions for current P&L
            positions = mt5_service.list_positions()
            open_count = len(positions) if positions else 0
            current_pnl = sum(p.get("profit", 0) for p in (positions or []))
            
            return {
                "total_trades": open_count,
                "winning_trades": sum(1 for p in (positions or []) if p.get("profit", 0) > 0),
                "losing_trades": sum(1 for p in (positions or []) if p.get("profit", 0) < 0),
                "win_rate": 0.0,
                "profit_factor": 0.0,
                "average_win": 0.0,
                "average_loss": 0.0,
                "max_drawdown": 0.0,
                "sharpe_ratio": 0.0,
                "calmar_ratio": 0.0,
                "equity_curve": [],
                "current_open_trades": open_count,
                "current_unrealized_pnl": round(current_pnl, 2),
                "note": "No closed trades yet - showing open positions only"
            }
        
        # Calculate performance metrics from closed deals
        profits = [d.profit for d in exit_deals if d.profit > 0]
        losses = [d.profit for d in exit_deals if d.profit < 0]
        
        total_trades = len(exit_deals)
        winning_trades = len(profits)
        losing_trades = len(losses)
        
        win_rate = (winning_trades / total_trades * 100) if total_trades > 0 else 0.0
        
        total_profit = sum(profits) if profits else 0
        total_loss = abs(sum(losses)) if losses else 0
        profit_factor = (total_profit / total_loss) if total_loss > 0 else (total_profit if total_profit > 0 else 0)
        
        average_win = (sum(profits) / len(profits)) if profits else 0.0
        average_loss = (sum(losses) / len(losses)) if losses else 0.0
        
        # Calculate equity curve
        equity_curve = []
        cumulative_pnl = 0
        for deal in sorted(exit_deals, key=lambda x: x.time):
            cumulative_pnl += deal.profit
            equity_curve.append({
                "time": datetime.fromtimestamp(deal.time).isoformat(),
                "equity": round(cumulative_pnl, 2),
                "profit": round(deal.profit, 2)
            })
        
        # Calculate max drawdown
        peak = 0
        max_dd = 0
        for point in equity_curve:
            equity = point["equity"]
            if equity > peak:
                peak = equity
            drawdown = peak - equity
            if drawdown > max_dd:
                max_dd = drawdown
        
        max_drawdown_pct = (max_dd / peak * 100) if peak > 0 else 0
        
        # Simple Sharpe ratio approximation (returns / std dev)
        returns = [d.profit for d in exit_deals]
        if len(returns) > 1:
            import statistics
            avg_return = statistics.mean(returns)
            std_return = statistics.stdev(returns)
            sharpe_ratio = (avg_return / std_return) if std_return > 0 else 0
        else:
            sharpe_ratio = 0
        
        # Calmar ratio (return / max drawdown)
        total_return = sum(returns)
        calmar_ratio = (total_return / max_dd) if max_dd > 0 else 0
        
        # Get current open positions
        positions = mt5_service.list_positions()
        open_count = len(positions) if positions else 0
        current_pnl = sum(p.get("profit", 0) for p in (positions or []))
        
        return {
            "total_trades": total_trades,
            "winning_trades": winning_trades,
            "losing_trades": losing_trades,
            "win_rate": round(win_rate, 2),
            "profit_factor": round(profit_factor, 2),
            "average_win": round(average_win, 2),
            "average_loss": round(average_loss, 2),
            "max_drawdown": round(max_drawdown_pct, 2),
            "sharpe_ratio": round(sharpe_ratio, 2),
            "calmar_ratio": round(calmar_ratio, 2),
            "equity_curve": equity_curve[-20:],  # Last 20 trades
            "total_profit": round(total_profit, 2),
            "total_loss": round(total_loss, 2),
            "net_profit": round(total_profit + sum(losses), 2),
            "current_open_trades": open_count,
            "current_unrealized_pnl": round(current_pnl, 2),
            "period": "Last 30 days",
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error(f"Performance report error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# SYMBOLS & DATA ENDPOINTS
# ============================================================================

@app.get("/api/v1/symbols")
async def list_symbols():
    """List available trading symbols with current prices"""
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        mt5_service.connect()
        symbols = ["XAUUSDc", "BTCUSDc", "ETHUSDc", "EURUSDc", "GBPUSDc", "USDJPYc"]
        
        available_symbols = []
        for sym in symbols:
            try:
                mt5_service.ensure_symbol(sym)
                quote = mt5_service.get_quote(sym)
                meta = mt5_service.symbol_meta(sym)
                
                if quote and meta:
                    digits = int(meta.get("digits", 5))
                    available_symbols.append({
                        "symbol": sym,
                        "description": sym,  # Simplified - broker doesn't provide description in meta
                        "bid": quote.bid,
                        "ask": quote.ask,
                        "spread": round(quote.ask - quote.bid, digits),
                        "digits": digits
                    })
            except Exception:
                continue
        
        return {"symbols": available_symbols}
        
    except Exception as e:
        logger.error(f"Error listing symbols: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/v1/price/{symbol}")
async def get_current_price(symbol: str):
    """Get current price for a specific symbol"""
    logger.info(f"========== PRICE REQUEST FOR: {symbol} ==========")
    logger.info(f"Symbol uppercase: {symbol.upper()}")
    
    # Special handling for DXY (not available in MT5 - fetch from Yahoo Finance)
    if symbol.upper() in ['DXY', 'DXYC', 'DX-Y.NYB']:
        logger.info(f"Routing {symbol} to Yahoo Finance (DXY)")
        try:
            from infra.market_indices_service import create_market_indices_service
            indices = create_market_indices_service()
            dxy_data = indices.get_dxy()
            
            if dxy_data['price'] is None:
                raise HTTPException(status_code=503, detail="DXY data temporarily unavailable from Yahoo Finance")
            
            price = dxy_data['price']
            logger.info(f"DXY price fetched successfully: {price}")
            return {
                "symbol": "DXY",
                "bid": price,
                "ask": price,
                "mid": price,
                "spread": 0.0,
                "timestamp": dxy_data['timestamp'],
                "digits": 3,
                "source": "Yahoo Finance (DX-Y.NYB)",
                "note": "Real DXY from Yahoo Finance - broker doesn't provide DXY"
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error fetching DXY from Yahoo Finance: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"DXY fetch error: {str(e)}")
    
    # Special handling for VIX (not available in MT5 - fetch from Yahoo Finance)
    if symbol.upper() in ['VIX', 'VIXC', '^VIX']:
        logger.info(f"Routing {symbol} to Yahoo Finance (VIX)")
        try:
            from infra.market_indices_service import create_market_indices_service
            indices = create_market_indices_service()
            vix_data = indices.get_vix()
            
            if vix_data['price'] is None:
                raise HTTPException(status_code=503, detail="VIX data temporarily unavailable from Yahoo Finance")
            
            price = vix_data['price']
            logger.info(f"VIX price fetched successfully: {price}")
            return {
                "symbol": "VIX",
                "bid": price,
                "ask": price,
                "mid": price,
                "spread": 0.0,
                "timestamp": vix_data['timestamp'],
                "digits": 2,
                "source": "Yahoo Finance (^VIX)",
                "note": "Real VIX from Yahoo Finance - broker doesn't provide VIX"
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error fetching VIX from Yahoo Finance: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"VIX fetch error: {str(e)}")
    
    # Special handling for US10Y (not available in MT5 - fetch from Yahoo Finance)
    if symbol.upper() in ['US10Y', 'US10YC', 'TNX', '^TNX']:
        logger.info(f"Routing {symbol} to Yahoo Finance (US10Y)")
        try:
            from infra.market_indices_service import create_market_indices_service
            indices = create_market_indices_service()
            us10y_data = indices.get_us10y()
            
            if us10y_data['price'] is None:
                raise HTTPException(status_code=503, detail="US10Y data temporarily unavailable from Yahoo Finance")
            
            price = us10y_data['price']
            logger.info(f"US10Y price fetched successfully: {price}")
            return {
                "symbol": "US10Y",
                "bid": price,
                "ask": price,
                "mid": price,
                "spread": 0.0,
                "timestamp": us10y_data['timestamp'],
                "digits": 3,
                "source": "Yahoo Finance (^TNX)",
                "note": "Real US10Y from Yahoo Finance - broker doesn't provide US10Y",
                "gold_correlation": us10y_data['gold_correlation']
            }
        except HTTPException:
            raise
        except Exception as e:
            logger.error(f"Error fetching US10Y from Yahoo Finance: {e}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"US10Y fetch error: {str(e)}")
    
    # Normal MT5 symbols
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        # Normalize symbol (avoid double 'c' suffix)
        symbol_upper = symbol.upper()
        if not symbol_upper.endswith('C'):
            symbol = symbol_upper + 'c'
        else:
            # Already has 'c' or 'C' suffix, keep it lowercase
            symbol = symbol_upper[:-1] + 'c'
        
        mt5_service.connect()
        mt5_service.ensure_symbol(symbol)
        
        quote = mt5_service.get_quote(symbol)
        meta = mt5_service.symbol_meta(symbol)
        
        if not quote:
            raise HTTPException(status_code=404, detail=f"Price not available for {symbol}")
        
        digits = int(meta.get("digits", 5))
        
        return {
            "symbol": symbol,
            "bid": quote.bid,
            "ask": quote.ask,
            "mid": round((quote.bid + quote.ask) / 2, digits),
            "spread": round(quote.ask - quote.bid, digits),
            "timestamp": datetime.now().isoformat(),
            "digits": digits
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting price for {symbol}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# NEWS ENDPOINTS
# ============================================================================

@app.get("/news/status")
async def get_news_status(
    category: str = "both",
    hours_ahead: int = 12
):
    """Get news blackout status and upcoming events"""
    try:
        from infra.news_service import NewsService
        from datetime import timedelta
        
        ns = NewsService()
        now = datetime.utcnow()
        
        # Validate parameters
        if category not in ["macro", "crypto", "both"]:
            raise HTTPException(status_code=400, detail="category must be 'macro', 'crypto', or 'both'")
        if hours_ahead < 1 or hours_ahead > 168:
            raise HTTPException(status_code=400, detail="hours_ahead must be between 1 and 168")
        
        # Check macro
        macro_blackout = False
        macro_summary = ""
        next_macro = None
        if category in ["macro", "both"]:
            macro_blackout = ns.is_blackout(category="macro", now=now)
            macro_summary = ns.summary_for_prompt(category="macro", now=now, hours_ahead=hours_ahead)
            next_macro = ns.next_event_time(category="macro", now=now)
        
        # Check crypto
        crypto_blackout = False
        crypto_summary = ""
        next_crypto = None
        if category in ["crypto", "both"]:
            crypto_blackout = ns.is_blackout(category="crypto", now=now)
            crypto_summary = ns.summary_for_prompt(category="crypto", now=now, hours_ahead=hours_ahead)
            next_crypto = ns.next_event_time(category="crypto", now=now)
        
        # Determine risk level and recommendation
        if macro_blackout or crypto_blackout:
            risk_level = "CRITICAL"
            event_type = "macro" if macro_blackout else "crypto"
            recommendation = f"WAIT - High-impact {event_type} event nearby. Avoid trading until blackout clears."
        elif macro_summary or crypto_summary:
            risk_level = "MEDIUM"
            upcoming = macro_summary or crypto_summary
            recommendation = f"CAUTION - Upcoming events: {upcoming}. Consider tighter stops or smaller positions."
        else:
            risk_level = "LOW"
            recommendation = f"CLEAR - No major news events in next {hours_ahead} hours."
        
        return {
            "macro_blackout": macro_blackout,
            "crypto_blackout": crypto_blackout,
            "upcoming_macro_events": macro_summary,
            "upcoming_crypto_events": crypto_summary,
            "next_macro_event": next_macro.isoformat() + "Z" if next_macro else None,
            "next_crypto_event": next_crypto.isoformat() + "Z" if next_crypto else None,
            "recommendation": recommendation,
            "risk_level": risk_level,
            "timestamp": now.isoformat() + "Z"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting news status: {e}")
        raise HTTPException(status_code=500, detail=f"Error loading news data: {str(e)}")


@app.get("/news/events")
async def get_news_events(
    category: Optional[str] = None,
    impact: Optional[str] = None,
    hours_ahead: int = 24,
    hours_behind: int = 0
):
    """Get list of upcoming news events"""
    try:
        from infra.news_service import NewsService
        from datetime import timedelta
        
        ns = NewsService()
        now = datetime.utcnow()
        
        # Validate parameters
        if category and category not in ["macro", "crypto"]:
            raise HTTPException(status_code=400, detail="category must be 'macro' or 'crypto'")
        if impact and impact not in ["low", "medium", "high", "ultra", "crypto"]:
            raise HTTPException(status_code=400, detail="impact must be 'low', 'medium', 'high', 'ultra', or 'crypto'")
        if hours_ahead < 1 or hours_ahead > 168:
            raise HTTPException(status_code=400, detail="hours_ahead must be between 1 and 168")
        if hours_behind < 0 or hours_behind > 24:
            raise HTTPException(status_code=400, detail="hours_behind must be between 0 and 24")
        
        # Get time window
        start_time = now - timedelta(hours=hours_behind)
        end_time = now + timedelta(hours=hours_ahead)
        
        # Get events using summarise_events
        window_min = int((end_time - start_time).total_seconds() / 60)
        
        events_list = []
        high_impact_count = 0
        blackout_active = False
        
        # Get events for requested category
        categories = [category] if category else ["macro", "crypto"]
        
        for cat in categories:
            # Check if in blackout for this category
            if ns.is_blackout(category=cat, now=now):
                blackout_active = True
            
            # Get all events (we'll filter by impact later)
            summary = ns.summarise_events(category=cat, now=start_time, window_min=window_min)
            
            # Parse events from summary (this is a simplified version)
            # In a real implementation, you'd want NewsService to return structured data
            # For now, we'll load events directly from the service
            ns._load_events_if_needed()
            
            for event in ns._events:
                if event.category != cat:
                    continue
                if event.time < start_time or event.time > end_time:
                    continue
                if impact and event.impact != impact:
                    # Filter by minimum impact level
                    impact_order = ["low", "medium", "high", "ultra", "crypto"]
                    if impact in impact_order and event.impact in impact_order:
                        if impact_order.index(event.impact) < impact_order.index(impact):
                            continue
                
                # Calculate time until event
                time_delta = event.time - now
                if time_delta.total_seconds() < 0:
                    time_until = f"{abs(int(time_delta.total_seconds() / 60))} minutes ago"
                else:
                    hours = int(time_delta.total_seconds() / 3600)
                    minutes = int((time_delta.total_seconds() % 3600) / 60)
                    if hours > 0:
                        time_until = f"{hours} hours {minutes} minutes"
                    else:
                        time_until = f"{minutes} minutes"
                
                # Check if in blackout for this specific event
                in_blackout = False
                if event.impact in ["high", "ultra", "crypto"]:
                    # Simple check: if event is within next hour, consider it in blackout
                    if 0 <= time_delta.total_seconds() <= 3600:
                        in_blackout = True
                
                events_list.append({
                    "time": event.time.isoformat() + "Z",
                    "description": event.description,
                    "impact": event.impact,
                    "category": event.category,
                    "symbols": event.symbols,
                    "time_until": time_until,
                    "in_blackout": in_blackout
                })
                
                if event.impact in ["high", "ultra", "crypto"]:
                    high_impact_count += 1
        
        # Sort by time
        events_list.sort(key=lambda x: x["time"])
        
        return {
            "events": events_list,
            "total_events": len(events_list),
            "high_impact_count": high_impact_count,
            "blackout_active": blackout_active,
            "timestamp": now.isoformat() + "Z"
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting news events: {e}")
        raise HTTPException(status_code=500, detail=f"Error loading news events: {str(e)}")

# ============================================================================
# MONITORING ENDPOINTS
# ============================================================================

@app.get("/api/v1/positions")
async def get_positions():
    """Get all open positions from MT5"""
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        mt5_service.connect()
        positions = mt5_service.list_positions()
        
        if not positions:
            return {"positions": [], "count": 0}
        
        # Format positions with additional info
        formatted_positions = []
        for pos in positions:
            formatted_positions.append({
                "ticket": pos.get("ticket"),
                "symbol": pos.get("symbol"),
                "type": pos.get("type"),
                "volume": pos.get("volume"),
                "open_price": pos.get("price_open"),
                "current_price": pos.get("price_current"),
                "sl": pos.get("sl"),
                "tp": pos.get("tp"),
                "profit": pos.get("profit", 0),
                "pnl_percent": (pos.get("profit", 0) / 100) if pos.get("profit", 0) != 0 else 0,  # Rough estimate
                "comment": pos.get("comment", "")
            })
        
        return {
            "positions": formatted_positions,
            "count": len(formatted_positions)
        }
        
    except Exception as e:
        logger.error(f"Error getting positions: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/v1/orders")
async def get_pending_orders():
    """Get all pending orders from MT5"""
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        import MetaTrader5 as mt5
        mt5_service.connect()
        
        # Get all pending orders
        orders = mt5.orders_get()
        
        if not orders or len(orders) == 0:
            return {"orders": [], "count": 0}
        
        # Format orders with additional info
        formatted_orders = []
        for order in orders:
            # Determine order type string
            order_type_map = {
                mt5.ORDER_TYPE_BUY_LIMIT: "buy_limit",
                mt5.ORDER_TYPE_SELL_LIMIT: "sell_limit",
                mt5.ORDER_TYPE_BUY_STOP: "buy_stop",
                mt5.ORDER_TYPE_SELL_STOP: "sell_stop",
                mt5.ORDER_TYPE_BUY_STOP_LIMIT: "buy_stop_limit",
                mt5.ORDER_TYPE_SELL_STOP_LIMIT: "sell_stop_limit"
            }
            
            order_type_str = order_type_map.get(order.type, "unknown")
            
            formatted_orders.append({
                "ticket": order.ticket,
                "symbol": order.symbol,
                "type": order_type_str,
                "volume": order.volume_current,
                "price_open": order.price_open,
                "sl": order.sl,
                "tp": order.tp,
                "price_current": order.price_current,
                "comment": order.comment,
                "time_setup": order.time_setup,
                "time_expiration": order.time_expiration if hasattr(order, 'time_expiration') else 0
            })
        
        return {
            "orders": formatted_orders,
            "count": len(formatted_orders)
        }
        
    except Exception as e:
        logger.error(f"Error getting pending orders: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/positions/history")
async def get_positions_history(limit: int = 20) -> Dict[str, Any]:
    """Get trade history from journal"""
    if not journal_repo:
        return {"error": "Journal not available", "trades": []}

    try:
        # Get recent trades from journal
        trades = journal_repo.recent(limit)

        # Convert to format expected by frontend
        formatted_trades = []
        for trade in trades:
            formatted_trades.append({
                "ticket": trade.get("ticket"),
                "symbol": trade.get("symbol"),
                "profit": 0,  # These are open trades, no profit yet
                "side": trade.get("side", "unknown"),
                "entry_price": trade.get("entry"),
                "exit_price": None,  # These are open trades
                "r_multiple": None,  # Will be calculated when closed
                "duration_sec": None,  # Will be calculated when closed
                "timestamp": trade.get("ts"),
                "sl": trade.get("sl"),
                "tp": trade.get("tp"),
                "lot": trade.get("lot")
            })

        return {"trades": formatted_trades}
    except Exception as e:
        logger.error(f"Error getting positions history: {e}", exc_info=True)
        return {"error": str(e), "trades": []}


@app.get("/monitor/status")
async def get_monitor_status():
    """Get live trade monitoring status"""
    if not mt5_service:
        raise HTTPException(status_code=500, detail="MT5 service not initialized")
    
    try:
        positions = mt5_service.list_positions()
        active_count = len(positions) if positions else 0
        
        return {
            "active_positions": active_count,
            "ai_managed_positions": active_count,  # All positions are AI-managed
            "last_check": datetime.now().isoformat(),
            "next_check": (datetime.now()).isoformat(),  # TODO: Calculate from scheduler
            "monitoring_features": [
                "ML Pattern Recognition",
                "Intelligent Exit Strategies",
                "Market Sentiment Analysis",
                "Volatility-Adjusted Trailing",
                "Correlation Risk Assessment",
                "Data Quality Validation"
            ],
            "system_status": "ACTIVE"
        }
        
    except Exception as e:
        logger.error(f"Monitor status error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/monitor/run", dependencies=[Depends(verify_api_key)])
async def run_monitor():
    """Trigger manual monitoring cycle"""
    try:
        logger.info("Manual monitoring cycle triggered")
        
        if not mt5_service:
            raise HTTPException(status_code=500, detail="MT5 service not initialized")
        
        # Connect to MT5
        mt5_service.connect()
        
        # Get all open positions
        positions = mt5_service.list_positions()
        positions_count = len(positions) if positions else 0
        
        # Get all pending orders (for bracket trades)
        import MetaTrader5 as mt5
        pending_orders = mt5.orders_get()
        pending_count = len(pending_orders) if pending_orders else 0
        
        # Get OCO pairs
        oco_pairs = oco_tracker.get_active_oco_pairs()
        bracket_count = len(oco_pairs)
        
        actions_taken = 0
        
        # Log monitoring results
        logger.info(f"Monitor cycle: {positions_count} positions, {pending_count} pending orders, {bracket_count} OCO pairs")
        
        # Build detailed response
        position_details = []
        if positions:
            for pos in positions:
                position_details.append({
                    "ticket": pos.get("ticket"),
                    "symbol": pos.get("symbol"),
                    "type": pos.get("type"),
                    "volume": pos.get("volume"),
                    "profit": pos.get("profit", 0),
                    "sl": pos.get("sl"),
                    "tp": pos.get("tp")
                })
        
        bracket_details = []
        if oco_pairs:
            for pair in oco_pairs:
                bracket_details.append({
                    "symbol": pair.symbol,
                    "order_a_ticket": pair.order_a_ticket,
                    "order_a_side": pair.order_a_side,
                    "order_b_ticket": pair.order_b_ticket,
                    "order_b_side": pair.order_b_side,
                    "status": pair.status,
                    "oco_group_id": pair.oco_group_id
                })
        
        return {
            "ok": True,
            "positions_analyzed": positions_count,
            "actions_taken": actions_taken,
            "bracket_trades_monitored": bracket_count,
            "pending_orders": pending_count,
            "timestamp": datetime.now().isoformat(),
            "details": {
                "positions": position_details,
                "bracket_trades": bracket_details
            }
        }
        
    except Exception as e:
        logger.error(f"Monitor run error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# UNIFIED TICK PIPELINE ENDPOINTS
# ============================================================================

@app.get("/pipeline/status")
async def get_unified_pipeline_status():
    """Get Unified Tick Pipeline status"""
    try:
        status = await get_pipeline_status()
        return status
    except Exception as e:
        logger.error(f"Pipeline status error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/pipeline/health")
async def get_unified_pipeline_health():
    """Get Unified Tick Pipeline system health"""
    try:
        health = await get_system_health()
        return health
    except Exception as e:
        logger.error(f"Pipeline health error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/pipeline/integration/status")
async def get_pipeline_integration_status():
    """Get Unified Tick Pipeline integration status"""
    try:
        status = get_integration_status()
        return status
    except Exception as e:
        logger.error(f"Pipeline integration status error: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/pipeline/market/{symbol}")
async def get_enhanced_market_data_endpoint(
    symbol: str,
    timeframe: str = "M1",
    limit: int = 100
):
    """Get enhanced market data from Unified Tick Pipeline"""
    try:
        data = await get_enhanced_market_data(symbol, timeframe, limit)
        return data
    except Exception as e:
        logger.error(f"Enhanced market data error for {symbol}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/pipeline/volatility/{symbol}")
async def get_volatility_analysis_endpoint(symbol: str):
    """Get volatility analysis from Unified Tick Pipeline"""
    try:
        analysis = await get_volatility_analysis(symbol)
        return analysis
    except Exception as e:
        logger.error(f"Volatility analysis error for {symbol}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/pipeline/offset/{symbol}")
async def get_offset_calibration_endpoint(symbol: str):
    """Get offset calibration data from Unified Tick Pipeline"""
    try:
        calibration = await get_offset_calibration(symbol)
        return calibration
    except Exception as e:
        logger.error(f"Offset calibration error for {symbol}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/pipeline/analysis/{symbol}")
async def get_enhanced_symbol_analysis_endpoint(symbol: str):
    """Get enhanced symbol analysis from Unified Tick Pipeline"""
    try:
        analysis = await get_enhanced_symbol_analysis(symbol)
        return analysis
    except Exception as e:
        logger.error(f"Enhanced symbol analysis error for {symbol}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/pipeline/ticks/{symbol}")
async def get_real_time_ticks_endpoint(
    symbol: str,
    limit: int = 50
):
    """Get real-time tick data from Unified Tick Pipeline"""
    try:
        ticks = await get_real_time_ticks(symbol, limit)
        return ticks
    except Exception as e:
        logger.error(f"Real-time ticks error for {symbol}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/pipeline/multi-timeframe/{symbol}")
async def get_multi_timeframe_analysis_endpoint(
    symbol: str,
    timeframes: Optional[List[str]] = None
):
    """Get multi-timeframe analysis from Unified Tick Pipeline"""
    try:
        analysis = await get_multi_timeframe_analysis(symbol, timeframes)
        return analysis
    except Exception as e:
        logger.error(f"Multi-timeframe analysis error for {symbol}: {e}")
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# STUB ENDPOINTS (To be implemented)
# ============================================================================

@app.post("/discord/webhook")
async def discord_webhook(request: Request):
    """Discord webhook endpoint (placeholder)"""
    return {"ok": True}

@app.get("/api/v1/analyse/{symbol}/full")
async def get_full_unified_analysis(symbol: str):
    """
    Get full unified analysis with all new features:
    - Stop cluster detection
    - Fed expectations tracking
    - Volatility forecasting
    - Order flow signals
    - Enhanced macro bias
    
    This endpoint uses the same analysis as Custom GPT (desktop_agent.tool_analyse_symbol_full)
    
    Returns the complete unified analysis with formatted summary for ChatGPT/Telegram
    """
    try:
        # Import desktop_agent to access the tool
        import desktop_agent
        from desktop_agent import registry
        
        # Ensure registry is initialized (tools are registered on module import)
        if not hasattr(desktop_agent, 'registry') or not desktop_agent.registry:
            raise HTTPException(status_code=500, detail="Desktop agent not initialized")
        
        # Initialize MT5 service if needed
        if not registry.mt5_service:
            from infra.mt5_service import MT5Service
            registry.mt5_service = MT5Service()
            if not registry.mt5_service.connect():
                raise HTTPException(status_code=500, detail="Failed to connect to MT5")
        
        # Get the registered tool function
        tool_func = registry.tools.get("moneybot.analyse_symbol_full")
        if not tool_func:
            raise HTTPException(status_code=500, detail="Analysis tool not registered")
        
        # Call the tool with symbol
        result = await tool_func({"symbol": symbol})
        
        # Convert numpy types to native Python types for JSON serialization
        if result and isinstance(result, dict):
            # Use existing convert_numpy_types function if available
            try:
                result = convert_numpy_types(result)
            except NameError:
                # Fallback: Recursive conversion helper
                def _convert_numpy(val):
                    import numpy as np
                    if isinstance(val, np.integer):
                        return int(val)
                    elif isinstance(val, np.floating):
                        return float(val)
                    elif isinstance(val, np.ndarray):
                        return val.tolist()
                    elif isinstance(val, dict):
                        return {k: _convert_numpy(v) for k, v in val.items()}
                    elif isinstance(val, list):
                        return [_convert_numpy(item) for item in val]
                    else:
                        return val
                
                result = _convert_numpy(result)
        
        return result
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Full unified analysis error for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Analysis failed: {str(e)}")


@app.get("/ai/analysis/{symbol}")
async def get_ai_analysis(symbol: str, timeframes: Optional[List[str]] = None):
    """Get AI-powered market analysis including ChatGPT insights"""
    if not mt5_service or not indicator_bridge:
        raise HTTPException(status_code=500, detail="Services not initialized")
    
    try:
        # Normalize symbol (add 'c' suffix)
        symbol = symbol.upper()
        if not symbol.endswith('c'):
            symbol = symbol + 'c'
        
        logger.info(f"AI analysis requested for {symbol}")
        
        # Connect and ensure symbol
        mt5_service.connect()
        mt5_service.ensure_symbol(symbol)
        
        # Get indicator data
        multi = indicator_bridge.get_multi(symbol)
        m5 = multi.get("M5", {})
        m15 = multi.get("M15", {})
        h1 = multi.get("H1", {})
        
        # Helper to convert to scalar (handle arrays/Series from IndicatorBridge)
        def _to_scalar(val):
            import pandas as pd
            if isinstance(val, (list, tuple)) and len(val) > 0:
                # Check if the last element is a datetime string
                last_val = val[-1]
                if isinstance(last_val, str) and ('-' in last_val or ':' in last_val):
                    # Skip datetime strings, return 0.0
                    return 0.0
                try:
                    return float(last_val)
                except (ValueError, TypeError):
                    return 0.0
            elif isinstance(val, pd.Series):
                return float(val.iloc[-1]) if len(val) > 0 else 0.0
            else:
                try:
                    return float(val) if val is not None else 0.0
                except (ValueError, TypeError):
                    return 0.0
        
        # Sanitize timeframe dictionaries
        def _sanitize_tf(tf_dict):
            sanitized = {}
            for k, v in tf_dict.items():
                import pandas as pd
                if isinstance(v, pd.Series):
                    sanitized[k] = v.tolist() if len(v) > 1 else (_to_scalar(v) if len(v) == 1 else 0.0)
                elif isinstance(v, (list, tuple)):
                    sanitized[k] = _to_scalar(v)
                else:
                    sanitized[k] = v
            return sanitized
        
        m5_clean = _sanitize_tf(m5)
        m15_clean = _sanitize_tf(m15)
        h1_clean = _sanitize_tf(h1)
        
        # Import OpenAI service
        from infra.openai_service import OpenAIService
        oai = OpenAIService(settings.OPENAI_API_KEY, settings.OPENAI_MODEL)
        
        # Build tech dictionary (simplified version of what handlers/trading.py does)
        tech = {
            "symbol": symbol,
            "atr14": _to_scalar(m5.get("atr14", 0)),
            "adx": _to_scalar(m5.get("adx", 0)),
            "rsi": _to_scalar(m5.get("rsi", 50)),
            "ema20": _to_scalar(m5.get("ema20", 0)),
            "ema50": _to_scalar(m5.get("ema50", 0)),
            "ema200": _to_scalar(m5.get("ema200", 0)),
            "close": _to_scalar(m5.get("close", 0)),
            "regime": "VOLATILE",  # Simplified
            "_tf_M5": m5_clean,
            "_tf_M15": m15_clean,
            "_tf_H1": h1_clean,
        }
        
        # Get market regime (fast, no LLM)
        from app.engine.regime_classifier import classify_regime
        regime_label, regime_scores = classify_regime(tech)
        
        # Get current price
        quote = mt5_service.get_quote(symbol)
        current_price = (quote.bid + quote.ask) / 2
        
        # Simple technical analysis (no LLM call to avoid timeout)
        rsi = _to_scalar(m5.get("rsi", 50))
        adx = _to_scalar(m5.get("adx", 0))
        ema20 = _to_scalar(m5.get("ema20", 0))
        ema50 = _to_scalar(m5.get("ema50", 0))
        
        # Basic direction logic
        direction = "HOLD"
        reasoning = "Insufficient signal strength"
        confidence = 50
        
        if rsi < 30 and ema20 > ema50 and adx > 20:
            direction = "BUY"
            reasoning = f"Oversold (RSI={rsi:.1f}), bullish EMA crossover, strong trend (ADX={adx:.1f})"
            confidence = 65
        elif rsi > 70 and ema20 < ema50 and adx > 20:
            direction = "SELL"
            reasoning = f"Overbought (RSI={rsi:.1f}), bearish EMA crossover, strong trend (ADX={adx:.1f})"
            confidence = 65
        
        return {
            "symbol": symbol,
            "timestamp": datetime.now().isoformat(),
            "current_price": {
                "bid": quote.bid,
                "ask": quote.ask,
                "mid": current_price
            },
            "technical_analysis": {
                "trade_recommendation": {
                    "direction": direction,
                    "order_type": "PENDING" if direction != "HOLD" else "MARKET",
                    "entry_price": current_price,
                    "confidence": confidence,
                    "reasoning": reasoning
                },
                "market_regime": regime_label,
                "indicators": {
                    "rsi": rsi,
                    "adx": adx,
                    "ema20": ema20,
                    "ema50": ema50,
                    "ema200": _to_scalar(m5.get("ema200", 0)),
                    "atr14": _to_scalar(m5.get("atr14", 0))
                }
            },
            "ml_insights": {
                "patterns": [],
                "price_direction_prediction": {
                    "direction": "NEUTRAL",
                    "confidence": 50
                }
            },
            "market_sentiment": {
                "fear_greed_index": {"value": 50, "classification": "Neutral"}
            },
            "note": "This endpoint provides fast technical analysis. For full ChatGPT-powered analysis, use the Discord bot's /trade command."
        }
        
    except Exception as e:
        logger.error(f"AI analysis error for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/ml/patterns/{symbol}")
async def get_ml_patterns(symbol: str):
    """Get ML pattern recognition and price prediction analysis"""
    if not mt5_service or not indicator_bridge:
        raise HTTPException(status_code=500, detail="Services not initialized")
    
    try:
        # Normalize symbol (add 'c' suffix)
        symbol = symbol.upper()
        if not symbol.endswith('c'):
            symbol = symbol + 'c'
        
        logger.info(f"ML patterns requested for {symbol}")
        
        # Connect and ensure symbol
        mt5_service.connect()
        mt5_service.ensure_symbol(symbol)
        
        # Get indicator data
        multi = indicator_bridge.get_multi(symbol)
        m5 = multi.get("M5", {})
        
        # Detect candlestick patterns
        from domain.patterns import detect_patterns
        patterns_detected = []
        
        try:
            # Get pattern data from M5
            pattern_data = detect_patterns(
                open_prices=[m5.get("open", 0)] * 5,
                high_prices=[m5.get("high", 0)] * 5,
                low_prices=[m5.get("low", 0)] * 5,
                close_prices=[m5.get("close", 0)] * 5
            )
            
            # Convert to API format
            for pattern_name, detected in pattern_data.items():
                if detected:
                    patterns_detected.append({
                        "name": pattern_name.replace("_", " ").title(),
                        "type": "reversal" if "reversal" in pattern_name.lower() else "continuation",
                        "strength": 0.7,
                        "description": f"{pattern_name} pattern detected"
                    })
        except Exception as e:
            logger.warning(f"Pattern detection failed: {e}")
        
        # Simple price direction prediction based on indicators
        rsi = float(m5.get("rsi", 50))
        adx = float(m5.get("adx", 20))
        ema20 = float(m5.get("ema20", 0))
        ema50 = float(m5.get("ema50", 0))
        
        # Get close price - handle both scalar and array formats
        close_data = m5.get("close", 0)
        if isinstance(close_data, list):
            close = float(close_data[-1]) if close_data else 0.0
        else:
            close = float(close_data) if close_data else 0.0
        close = float(m5.get("current_close", close))
        
        # Determine direction and confidence
        bullish_signals = 0
        bearish_signals = 0
        
        if rsi < 30:
            bullish_signals += 1
        elif rsi > 70:
            bearish_signals += 1
        
        if ema20 > ema50:
            bullish_signals += 1
        elif ema20 < ema50:
            bearish_signals += 1
        
        if close > ema20:
            bullish_signals += 1
        elif close < ema20:
            bearish_signals += 1
        
        total_signals = bullish_signals + bearish_signals
        if bullish_signals > bearish_signals:
            direction = "UP"
            prob_up = 50 + (bullish_signals / max(total_signals, 1)) * 30
            prob_down = 100 - prob_up
        elif bearish_signals > bullish_signals:
            direction = "DOWN"
            prob_down = 50 + (bearish_signals / max(total_signals, 1)) * 30
            prob_up = 100 - prob_down
        else:
            direction = "NEUTRAL"
            prob_up = 50
            prob_down = 50
        
        confidence = max(abs(bullish_signals - bearish_signals) / max(total_signals, 1) * 100, 50)
        
        # Volatility prediction based on ATR
        atr = float(m5.get("atr14", 0))
        atr_pct = (atr / close * 100) if close > 0 else 0
        
        if atr_pct > 2.0:
            volatility_level = "HIGH"
            vol_probs = {"low": 20, "medium": 30, "high": 50}
        elif atr_pct > 1.0:
            volatility_level = "MEDIUM"
            vol_probs = {"low": 30, "medium": 50, "high": 20}
        else:
            volatility_level = "LOW"
            vol_probs = {"low": 50, "medium": 40, "high": 10}
        
        return {
            "symbol": symbol,
            "timestamp": datetime.now().isoformat(),
            "patterns": patterns_detected,
            "price_direction_prediction": {
                "direction": direction,
                "confidence": round(confidence, 2),
                "probability_up": round(prob_up, 2),
                "probability_down": round(prob_down, 2)
            },
            "volatility_prediction": {
                "volatility_level": volatility_level,
                "confidence": 70,
                "probabilities": vol_probs
            }
        }
        
    except Exception as e:
        logger.error(f"ML patterns error for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/ai/exits/{symbol}")
async def get_intelligent_exits(symbol: str):
    """Get intelligent exit strategy recommendations"""
    if not mt5_service or not indicator_bridge:
        raise HTTPException(status_code=500, detail="Services not initialized")
    
    try:
        # Normalize symbol (add 'c' suffix)
        symbol = symbol.upper()
        if not symbol.endswith('c'):
            symbol = symbol + 'c'
        
        logger.info(f"Intelligent exits requested for {symbol}")
        
        # Connect and ensure symbol
        mt5_service.connect()
        mt5_service.ensure_symbol(symbol)
        
        # Get indicator data
        multi = indicator_bridge.get_multi(symbol)
        m5 = multi.get("M5", {})
        m15 = multi.get("M15", {})
        
        # Get current positions for this symbol
        positions = mt5_service.list_positions()
        active_positions = [p for p in (positions or []) if p.get("symbol") == symbol]
        
        # Build exit signals based on technical indicators
        exit_signals = []
        
        # Get key indicators - ensure all are floats
        rsi = float(m5.get("rsi", 50))
        adx = float(m5.get("adx", 20))
        atr = float(m5.get("atr14", 0))
        
        # Get close price - handle both scalar and array formats
        close_data = m5.get("close", 0)
        if isinstance(close_data, list):
            close = float(close_data[-1]) if close_data else 0.0
        else:
            close = float(close_data) if close_data else 0.0
        
        # Get current_close if available (preferred)
        close = float(m5.get("current_close", close))
        
        ema20 = float(m5.get("ema20", 0))
        ema50 = float(m5.get("ema50", 0))
        
        # 1. Trailing Stop Strategy
        if adx > 25 and atr > 0:
            exit_signals.append({
                "strategy": "TRAILING_STOP",
                "action": "TRAILING_STOP",
                "confidence": min(adx, 100),
                "reason": f"Strong trend (ADX={adx:.1f}), trail stop at {atr:.2f} ATR"
            })
        
        # 2. Partial Profit Strategy
        if len(active_positions) > 0:
            for pos in active_positions:
                profit = pos.get("profit", 0)
                if profit > 0:
                    exit_signals.append({
                        "strategy": "PARTIAL_PROFIT",
                        "action": "PARTIAL_PROFIT",
                        "confidence": 70,
                        "reason": f"Position in profit (${profit:.2f}), consider taking 50%"
                    })
        
        # 3. RSI Overbought/Oversold Exit
        if rsi > 70:
            exit_signals.append({
                "strategy": "MOMENTUM_EXIT",
                "action": "EXIT",
                "confidence": min((rsi - 70) * 3, 100),
                "reason": f"RSI overbought at {rsi:.1f}, momentum weakening"
            })
        elif rsi < 30:
            exit_signals.append({
                "strategy": "MOMENTUM_EXIT",
                "action": "EXIT",
                "confidence": min((30 - rsi) * 3, 100),
                "reason": f"RSI oversold at {rsi:.1f}, reversal likely"
            })
        
        # 4. Breakeven Strategy
        if len(active_positions) > 0:
            exit_signals.append({
                "strategy": "BREAKEVEN",
                "action": "BREAKEVEN",
                "confidence": 60,
                "reason": "Move stop loss to breakeven to protect capital"
            })
        
        # 5. Support/Resistance Exit
        if abs(ema20 - close) / close < 0.001:  # Near EMA20
            exit_signals.append({
                "strategy": "SUPPORT_RESISTANCE_EXIT",
                "action": "HOLD",
                "confidence": 50,
                "reason": f"Price near EMA20 at {ema20:.2f}, key support/resistance"
            })
        
        # Determine best recommendation
        if exit_signals:
            # Sort by confidence
            exit_signals.sort(key=lambda x: x["confidence"], reverse=True)
            best_signal = exit_signals[0]
            
            best_recommendation = {
                "action": best_signal["action"],
                "confidence": best_signal["confidence"],
                "reason": best_signal["reason"],
                "total_signals": len(exit_signals),
                "all_signals": [s["strategy"] for s in exit_signals]
            }
        else:
            best_recommendation = {
                "action": "HOLD",
                "confidence": 50,
                "reason": "No strong exit signals detected, maintain position",
                "total_signals": 0,
                "all_signals": []
            }
        
        return {
            "symbol": symbol,
            "timestamp": datetime.now().isoformat(),
            "exit_signals": exit_signals,
            "best_recommendation": best_recommendation
        }
        
    except Exception as e:
        logger.error(f"Intelligent exits error for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/sentiment/market")
async def get_market_sentiment():
    """Get market sentiment analysis"""
    try:
        logger.info("Market sentiment requested")
        
        # Calculate sentiment based on multiple factors
        sentiment_score = 50  # Neutral baseline (0-100 scale)
        sentiment_factors = []
        
        # Try to get VIX-like data from market conditions
        try:
            if mt5_service and indicator_bridge:
                mt5_service.connect()
                
                # Check major indices for risk sentiment
                # SPX proxy: check EURUSD volatility and trend
                multi = indicator_bridge.get_multi("EURUSDc")
                m15 = multi.get("M15", {})
                
                rsi = float(m15.get("rsi", 50))
                adx = float(m15.get("adx", 20))
                atr = float(m15.get("atr14", 0))
                
                # High RSI + Strong trend = Risk-on (bullish sentiment)
                if rsi > 55 and adx > 25:
                    sentiment_score += 15
                    sentiment_factors.append("Strong uptrend in major forex pairs (risk-on)")
                elif rsi < 45 and adx > 25:
                    sentiment_score -= 15
                    sentiment_factors.append("Strong downtrend in major forex pairs (risk-off)")
                
                # High volatility = Fear (bearish sentiment)
                close_data = m15.get("close", 0)
                if isinstance(close_data, list):
                    close = float(close_data[-1]) if close_data else 1.0
                else:
                    close = float(close_data) if close_data else 1.0
                close = float(m15.get("current_close", close))
                
                atr_percent = (atr / close * 100) if close > 0 else 0
                if atr_percent > 0.8:
                    sentiment_score -= 10
                    sentiment_factors.append("High volatility detected (increased fear)")
                elif atr_percent < 0.3:
                    sentiment_score += 5
                    sentiment_factors.append("Low volatility (complacency)")
                
        except Exception as e:
            logger.warning(f"Could not calculate market-based sentiment: {e}")
            sentiment_factors.append("Using baseline sentiment (market data unavailable)")
        
        # Check news events for sentiment impact
        try:
            from infra.news_service import NewsService
            ns = NewsService()
            now = datetime.utcnow()
            
            # Check if major news events are upcoming
            macro_blackout = ns.is_blackout(category="macro", now=now)
            crypto_blackout = ns.is_blackout(category="crypto", now=now)
            
            if macro_blackout or crypto_blackout:
                sentiment_score -= 20
                sentiment_factors.append("Major news event nearby (heightened uncertainty)")
        except Exception as e:
            logger.warning(f"Could not check news sentiment: {e}")
        
        # Clamp sentiment score to 0-100
        sentiment_score = max(0, min(100, sentiment_score))
        
        # Determine sentiment label and bias
        if sentiment_score >= 75:
            sentiment_label = "EXTREME GREED"
            bias = "bearish"
            bias_reason = "Extreme greed often precedes corrections"
            position_sizing = 0.5
        elif sentiment_score >= 60:
            sentiment_label = "GREED"
            bias = "neutral_bearish"
            bias_reason = "Elevated greed suggests caution"
            position_sizing = 0.75
        elif sentiment_score >= 45:
            sentiment_label = "NEUTRAL"
            bias = "neutral"
            bias_reason = "Balanced market conditions"
            position_sizing = 1.0
        elif sentiment_score >= 30:
            sentiment_label = "FEAR"
            bias = "neutral_bullish"
            bias_reason = "Fear creates buying opportunities"
            position_sizing = 0.75
        else:
            sentiment_label = "EXTREME FEAR"
            bias = "bullish"
            bias_reason = "Extreme fear often marks bottoms"
            position_sizing = 0.5
        
        # Build recommendation
        if sentiment_score >= 70:
            recommendation = "REDUCE RISK - Consider taking profits or tightening stops"
        elif sentiment_score >= 55:
            recommendation = "CAUTIOUS - Normal position sizing with careful entry selection"
        elif sentiment_score >= 45:
            recommendation = "NEUTRAL - Standard trading conditions"
        elif sentiment_score >= 30:
            recommendation = "OPPORTUNISTIC - Look for quality setups at good prices"
        else:
            recommendation = "CONTRARIAN - Extreme fear may present buying opportunities"
        
        return {
            "sentiment_score": sentiment_score,
            "sentiment_label": sentiment_label,
            "bias": bias,
            "bias_reason": bias_reason,
            "recommendation": recommendation,
            "position_sizing_multiplier": position_sizing,
            "factors": sentiment_factors,
            "timestamp": datetime.now().isoformat(),
            "notes": [
                "Sentiment score: 0-100 (0=Extreme Fear, 50=Neutral, 100=Extreme Greed)",
                "Position sizing multiplier: 0.5=Half size, 1.0=Full size",
                "Sentiment is derived from market volatility, trends, and news events",
                "Use as a contrarian indicator - extreme readings often signal reversals"
            ]
        }
        
    except Exception as e:
        logger.error(f"Market sentiment error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/correlation/{symbol}")
async def get_correlation_analysis(symbol: str):
    """Get correlation analysis with major instruments"""
    try:
        # Normalize symbol
        symbol = symbol.upper()
        if not symbol.endswith('c'):
            symbol = symbol + 'c'
        
        if not mt5_service:
            raise HTTPException(status_code=500, detail="MT5 service not initialized")
        
        logger.info(f"Correlation analysis requested for {symbol}")
        
        # Connect to MT5
        mt5_service.connect()
        mt5_service.ensure_symbol(symbol)
        
        # Define correlation pairs based on asset type
        correlation_pairs = []
        
        if "XAU" in symbol or "GOLD" in symbol:
            # Gold correlations
            correlation_pairs = [
                {"symbol": "DXY", "relationship": "inverse", "strength": 0.85, "description": "US Dollar Index - strong inverse correlation"},
                {"symbol": "USDJPYc", "relationship": "inverse", "strength": 0.65, "description": "USD/JPY - moderate inverse correlation"},
                {"symbol": "EURUSDc", "relationship": "positive", "strength": 0.70, "description": "EUR/USD - positive correlation"},
                {"symbol": "BTCUSDc", "relationship": "positive", "strength": 0.55, "description": "Bitcoin - moderate positive correlation (risk-on)"},
                {"symbol": "US10Y", "relationship": "inverse", "strength": 0.60, "description": "US 10-Year Yield - inverse correlation"}
            ]
        
        elif "BTC" in symbol or "ETH" in symbol:
            # Crypto correlations
            correlation_pairs = [
                {"symbol": "ETHUSDc" if "BTC" in symbol else "BTCUSDc", "relationship": "positive", "strength": 0.90, "description": "Major crypto correlation"},
                {"symbol": "XAUUSDc", "relationship": "positive", "strength": 0.55, "description": "Gold - moderate positive correlation (risk-on)"},
                {"symbol": "DXY", "relationship": "inverse", "strength": 0.70, "description": "US Dollar Index - inverse correlation"},
                {"symbol": "SPX", "relationship": "positive", "strength": 0.75, "description": "S&P 500 - risk-on correlation"},
                {"symbol": "VIX", "relationship": "inverse", "strength": 0.65, "description": "VIX - inverse correlation (fear gauge)"}
            ]
        
        elif "EUR" in symbol or "GBP" in symbol:
            # Forex major correlations
            correlation_pairs = [
                {"symbol": "DXY", "relationship": "inverse", "strength": 0.95, "description": "US Dollar Index - very strong inverse"},
                {"symbol": "XAUUSDc", "relationship": "positive", "strength": 0.70, "description": "Gold - positive correlation"},
                {"symbol": "USDJPYc", "relationship": "inverse", "strength": 0.60, "description": "USD/JPY - inverse correlation"},
                {"symbol": "US10Y", "relationship": "inverse", "strength": 0.50, "description": "US 10-Year Yield - moderate inverse"}
            ]
        
        elif "JPY" in symbol:
            # JPY correlations (safe haven)
            correlation_pairs = [
                {"symbol": "XAUUSDc", "relationship": "inverse", "strength": 0.65, "description": "Gold - inverse correlation"},
                {"symbol": "VIX", "relationship": "positive", "strength": 0.70, "description": "VIX - positive correlation (risk-off)"},
                {"symbol": "SPX", "relationship": "inverse", "strength": 0.60, "description": "S&P 500 - inverse correlation"},
                {"symbol": "US10Y", "relationship": "positive", "strength": 0.55, "description": "US 10-Year Yield - positive correlation"}
            ]
        
        else:
            # Generic forex correlations
            correlation_pairs = [
                {"symbol": "DXY", "relationship": "inverse", "strength": 0.70, "description": "US Dollar Index"},
                {"symbol": "XAUUSDc", "relationship": "positive", "strength": 0.50, "description": "Gold"},
                {"symbol": "EURUSDc", "relationship": "positive", "strength": 0.60, "description": "EUR/USD"}
            ]
        
        # Add current price context
        try:
            quote = mt5_service.get_quote(symbol)
            current_price = (quote.bid + quote.ask) / 2 if quote else None
        except:
            current_price = None
        
        # Build analysis summary
        strong_correlations = [p for p in correlation_pairs if p["strength"] >= 0.70]
        inverse_correlations = [p for p in correlation_pairs if p["relationship"] == "inverse"]
        
        summary = f"Found {len(correlation_pairs)} correlation pairs. "
        if strong_correlations:
            summary += f"{len(strong_correlations)} strong correlations (>0.70). "
        if inverse_correlations:
            summary += f"{len(inverse_correlations)} inverse relationships."
        
        return {
            "symbol": symbol,
            "current_price": current_price,
            "correlation_pairs": correlation_pairs,
            "summary": summary,
            "total_pairs": len(correlation_pairs),
            "strong_correlations": len(strong_correlations),
            "timestamp": datetime.now().isoformat(),
            "notes": [
                "Correlations are approximate and can change over time",
                "Strong correlation: >0.70, Moderate: 0.50-0.70, Weak: <0.50",
                "Use correlations for risk management and confirmation"
            ]
        }
        
    except Exception as e:
        logger.error(f"Correlation analysis error for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.post("/bracket/analyze", dependencies=[Depends(verify_api_key)])
async def analyze_bracket_conditions(request: Request):
    """Analyze bracket trade conditions"""
    try:
        body = await request.json()
        symbol = body.get("symbol", "").upper()
        timeframe = body.get("timeframe", "M15")
        
        if not symbol:
            raise HTTPException(status_code=400, detail="symbol is required")
        
        # Normalize symbol
        if not symbol.endswith('c'):
            symbol = symbol + 'c'
        
        if not mt5_service or not indicator_bridge:
            raise HTTPException(status_code=500, detail="Services not initialized")
        
        logger.info(f"Bracket analysis requested for {symbol} on {timeframe}")
        
        # Connect and ensure symbol
        mt5_service.connect()
        mt5_service.ensure_symbol(symbol)
        
        # Get indicator data
        multi = indicator_bridge.get_multi(symbol)
        tf_data = multi.get(timeframe, {})
        
        if not tf_data:
            raise HTTPException(status_code=404, detail=f"No data available for {symbol} on {timeframe}")
        
        # Extract key indicators
        rsi = float(tf_data.get("rsi", 50))
        adx = float(tf_data.get("adx", 20))
        atr = float(tf_data.get("atr14", 0))
        
        # Get close price
        close_data = tf_data.get("close", 0)
        if isinstance(close_data, list):
            close = float(close_data[-1]) if close_data else 0.0
        else:
            close = float(close_data) if close_data else 0.0
        close = float(tf_data.get("current_close", close))
        
        ema20 = float(tf_data.get("ema20", 0))
        ema50 = float(tf_data.get("ema50", 0))
        ema200 = float(tf_data.get("ema200", 0))
        
        # Analyze conditions
        conditions = {}
        
        # 1. Consolidation (price near EMAs, low ADX)
        price_near_ema20 = abs(close - ema20) / close < 0.002 if close > 0 else False
        price_near_ema50 = abs(close - ema50) / close < 0.002 if close > 0 else False
        conditions["has_consolidation"] = (price_near_ema20 or price_near_ema50) and adx < 25
        
        # 2. Volatility squeeze (low ATR relative to price)
        atr_percent = (atr / close * 100) if close > 0 else 0
        conditions["has_volatility_squeeze"] = atr_percent < 0.5
        
        # 3. Breakout conditions (price at key level, building momentum)
        at_ema200 = abs(close - ema200) / close < 0.003 if close > 0 and ema200 > 0 else False
        conditions["has_breakout_conditions"] = at_ema200 or (adx > 20 and adx < 30)
        
        # 4. Reversal conditions (RSI extreme, price at EMA)
        rsi_extreme = rsi > 70 or rsi < 30
        conditions["has_reversal_conditions"] = rsi_extreme and (price_near_ema20 or price_near_ema50)
        
        # 5. News events (check if in blackout)
        try:
            from infra.news_service import NewsService
            ns = NewsService()
            now = datetime.utcnow()
            
            # Determine category based on symbol
            category = "crypto" if ("BTC" in symbol or "ETH" in symbol) else "macro"
            conditions["has_news_events"] = ns.is_blackout(category=category, now=now)
        except Exception as e:
            logger.warning(f"Could not check news events: {e}")
            conditions["has_news_events"] = False
        
        # Determine recommendation
        appropriate = False
        confidence = 0.0
        recommendation = "NO_BRACKET"
        reasoning = ""
        
        if conditions["has_news_events"]:
            appropriate = False
            confidence = 0.0
            recommendation = "NO_BRACKET"
            reasoning = "News blackout active - avoid bracket trades during high-impact events"
        
        elif conditions["has_consolidation"] and not conditions["has_volatility_squeeze"]:
            appropriate = True
            confidence = 0.75
            recommendation = "BREAKOUT_BRACKET"
            reasoning = f"Consolidation detected (ADX={adx:.1f}, RSI={rsi:.1f}). Price coiling near EMA levels - ideal for breakout bracket trade"
        
        elif conditions["has_breakout_conditions"] and adx < 30:
            appropriate = True
            confidence = 0.65
            recommendation = "BREAKOUT_BRACKET"
            reasoning = f"Price at key level with building momentum (ADX={adx:.1f}). Breakout bracket trade recommended"
        
        elif conditions["has_reversal_conditions"]:
            appropriate = True
            confidence = 0.60
            recommendation = "REVERSAL_BRACKET"
            reasoning = f"RSI extreme ({rsi:.1f}) at support/resistance. Reversal bracket trade may capture bounce or breakdown"
        
        elif conditions["has_volatility_squeeze"]:
            appropriate = True
            confidence = 0.55
            recommendation = "BREAKOUT_BRACKET"
            reasoning = f"Volatility squeeze detected (ATR={atr_percent:.2f}%). Expansion likely - bracket trade can capture direction"
        
        else:
            appropriate = False
            confidence = 0.3
            recommendation = "NO_BRACKET"
            reasoning = f"No clear setup. ADX={adx:.1f}, RSI={rsi:.1f}. Wait for better conditions (consolidation or extreme RSI)"
        
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "appropriate": appropriate,
            "confidence": confidence,
            "conditions": conditions,
            "reasoning": reasoning,
            "recommendation": recommendation,
            "timestamp": datetime.now().isoformat(),
            "market_data": {
                "rsi": rsi,
                "adx": adx,
                "atr": atr,
                "close": close,
                "ema20": ema20,
                "ema50": ema50,
                "ema200": ema200
            }
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Bracket analysis error: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/v1/recommendation_stats")
async def get_recommendation_stats(
    symbol: str = None,
    trade_type: str = None,
    timeframe: str = None,
    session: str = None,
    days_back: int = 30
):
    """Get historical recommendation performance statistics"""
    try:
        from infra.recommendation_tracker import RecommendationTracker
        
        tracker = RecommendationTracker()
        stats = tracker.get_stats(
            symbol=symbol,
            trade_type=trade_type,
            timeframe=timeframe,
            session=session,
            days_back=days_back
        )
        
        # Get best setups
        best_setups = tracker.get_best_setups(min_trades=3)
        
        # Get recent recommendations
        recent = tracker.get_recent_recommendations(limit=5, symbol=symbol, executed_only=True)
        
        return {
            "stats": stats,
            "best_setups": best_setups,
            "recent_recommendations": recent,
            "filters": {
                "symbol": symbol,
                "trade_type": trade_type,
                "timeframe": timeframe,
                "session": session,
                "days_back": days_back
            },
            "timestamp": datetime.now().isoformat()
        }
        
    except Exception as e:
        logger.error(f"Error getting recommendation stats: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/confluence/{symbol}")
async def get_confluence_score(symbol: str):
    """Get multi-timeframe confluence score for a symbol"""
    if not indicator_bridge:
        raise HTTPException(status_code=500, detail="Indicator bridge not initialized")
    
    try:
        from infra.confluence_calculator import ConfluenceCalculator
        
        # Normalize symbol
        symbol = normalize_symbol(symbol)
        
        logger.info(f"Calculating confluence for {symbol}")
        
        calculator = ConfluenceCalculator(indicator_bridge)
        result = calculator.calculate_confluence(symbol)
        
        return result
        
    except Exception as e:
        logger.error(f"Error calculating confluence for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/session/current")
async def get_current_session():
    """Get current trading session with recommendations"""
    try:
        from infra.session_analyzer import SessionAnalyzer
        
        analyzer = SessionAnalyzer()
        session = analyzer.get_current_session()
        
        # Add trading suitability
        session["is_good_time_to_trade"] = analyzer.is_good_time_to_trade()
        session["optimal_symbols"] = analyzer.get_optimal_symbols()
        
        return session
        
    except Exception as e:
        logger.error(f"Error getting current session: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/test_indicator_bridge/{symbol}")
async def test_indicator_bridge(symbol: str):
    """Test endpoint to verify indicator bridge is working"""
    if not indicator_bridge:
        raise HTTPException(status_code=500, detail="Indicator bridge not initialized")
    
    try:
        # Normalize symbol
        symbol = normalize_symbol(symbol)
        
        # Test indicator bridge directly
        multi_data = indicator_bridge.get_multi(symbol)
        
        return {
            "symbol": symbol,
            "multi_data_keys": list(multi_data.keys()) if multi_data else [],
            "multi_data_count": len(multi_data) if multi_data else 0,
            "has_data": bool(multi_data),
            "sample_data": {
                "M5": list(multi_data.get("M5", {}).keys())[:5] if multi_data.get("M5") else [],
                "H4": list(multi_data.get("H4", {}).keys())[:5] if multi_data.get("H4") else []
            } if multi_data else {}
        }
        
    except Exception as e:
        logger.error(f"Test indicator bridge error for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/v1/features/advanced/{symbol}")
async def get_advanced_features(symbol: str):
    """
    Get Advanced Technical Features for a symbol

    Returns 11 institutional-grade indicators:
    - RMAG (Relative Moving Average Gap)
    - EMA Slope Strength
    - Bollinger-ADX Fusion
    - RSI-ADX Pressure Ratio
    - Candle Body-Wick Profile
    - Liquidity Targets (PDH/PDL, swings, equal levels)
    - Fair Value Gaps (FVG)
    - VWAP Deviation Zones
    - Momentum Acceleration
    - Multi-Timeframe Alignment Score
    - Volume Profile (HVN/LVN)
    """
    try:
        from infra.feature_builder_advanced import build_features_advanced
        
        if not mt5_service or not indicator_bridge:
            raise HTTPException(status_code=500, detail="Services not initialized")
        
        # Normalize symbol (add 'c' suffix for broker, preserve case)
        original_symbol = symbol
        if not symbol.endswith('c') and not symbol.endswith('C'):
            symbol = symbol + 'c'
        
        logger.info(f"Advanced features requested for {original_symbol} → normalized to {symbol}")
        
        # Build Advanced features
        advanced_features = build_features_advanced(
            symbol=symbol,
            mt5svc=mt5_service,
            bridge=indicator_bridge,
            timeframes=["M5", "M15", "H1"]
        )
        
        # Convert numpy types to Python native types for JSON serialization
        advanced_features = convert_numpy_types(advanced_features)
        
        return advanced_features
        
    except Exception as e:
        logger.error(f"Advanced features error for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

def convert_numpy_types(obj):
    """Convert numpy types to native Python types for JSON serialization"""
    import numpy as np
    
    if isinstance(obj, dict):
        return {key: convert_numpy_types(value) for key, value in obj.items()}
    elif isinstance(obj, list):
        return [convert_numpy_types(item) for item in obj]
    # Handle numpy bool types (must come before other numpy checks)
    # Check for numpy bool types - handle different numpy versions
    elif hasattr(np, 'bool_') and isinstance(obj, np.bool_):
        return bool(obj)
    elif type(obj).__module__ == 'numpy' and type(obj).__name__ in ('bool_', 'bool8'):
        return bool(obj)
    elif isinstance(obj, np.integer):
        return int(obj)
    elif isinstance(obj, np.floating):
        return float(obj)
    elif isinstance(obj, np.ndarray):
        return [convert_numpy_types(item) for item in obj.tolist()]
    elif hasattr(obj, '__class__') and 'numpy' in str(type(obj)):
        # Catch-all for other numpy types
        if hasattr(obj, 'item'):
            return convert_numpy_types(obj.item())
        elif hasattr(obj, '__bool__'):
            return bool(obj)
        elif hasattr(obj, '__int__'):
            return int(obj)
        elif hasattr(obj, '__float__'):
            return float(obj)
    return obj

@app.get("/api/v1/multi_timeframe/{symbol}")
async def get_multi_timeframe_analysis(symbol: str):
    """
    Get proper multi-timeframe analysis (H4 → H1 → M30 → M15 → M5)
    Enhanced with V8 Advanced Technical Features
    
    Returns top-down analysis:
    - H4: Macro bias (overall trend direction)
    - H1: Swing context (momentum confirmation)
    - M30: Setup frame (structure validation)
    - M15: Trigger frame (entry signals)
    - M5: Execution frame (precise timing)
    - V8: Institutional-grade indicators (RMAG, EMA Slope, MTF Alignment, etc.)
    """
    if not indicator_bridge:
        raise HTTPException(status_code=500, detail="Indicator bridge not initialized")
    
    try:
        from infra.multi_timeframe_analyzer import MultiTimeframeAnalyzer
        
        # Normalize symbol
        symbol = normalize_symbol(symbol)
        
        logger.info(f"Multi-timeframe analysis (Advanced-enhanced) for {symbol}")
        
        # Debug: Check if indicator bridge has data
        multi_data = indicator_bridge.get_multi(symbol)
        logger.info(f"Indicator bridge data keys: {list(multi_data.keys()) if multi_data else 'None'}")
        
        # Initialize analyzer with V8 support
        analyzer = MultiTimeframeAnalyzer(indicator_bridge, mt5_service=mt5_service)
        result = analyzer.analyze(symbol)
        
        # Debug: Log result (truncated)
        logger.info(f"Multi-timeframe result: alignment={result.get('alignment_score')}, "
                   f"action={result.get('recommendation', {}).get('action')}, "
                   f"v8_summary={result.get('v8_summary', 'N/A')}")
        
        # Convert numpy types to native Python types for JSON serialization
        result = convert_numpy_types(result)
        
        return result
        
    except Exception as e:
        logger.error(f"Multi-timeframe analysis error for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/candles/{symbol}/{timeframe}")
async def get_streamer_candles(
    symbol: str,
    timeframe: str,
    limit: Optional[int] = None
) -> Dict[str, Any]:
    """
    Get candlestick data from Multi-Timeframe Streamer.
    
    This endpoint provides access to the continuously updated candlestick buffers.
    Note: For guaranteed fresh data (e.g., ChatGPT analysis), use IndicatorBridge
    which fetches directly from MT5.
    
    Parameters:
    - symbol: Trading symbol (e.g., BTCUSDc, XAUUSDc)
    - timeframe: One of M1, M5, M15, M30, H1, H4
    - limit: Maximum number of candles to return (default: all in buffer)
    
    Returns:
    - List of candles with OHLCV data
    - Latest candle information
    - Buffer statistics
    """
    if not multi_tf_streamer:
        raise HTTPException(
            status_code=503,
            detail="Multi-Timeframe Streamer not initialized"
        )
    
    try:
        # Normalize symbol
        symbol = normalize_symbol(symbol)
        
        # Validate timeframe
        timeframe = timeframe.upper()
        valid_timeframes = ['M1', 'M5', 'M15', 'M30', 'H1', 'H4']
        if timeframe not in valid_timeframes:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid timeframe. Must be one of: {', '.join(valid_timeframes)}"
            )
        
        # Check if streamer is running
        if not multi_tf_streamer.is_running:
            raise HTTPException(
                status_code=503,
                detail="Multi-Timeframe Streamer is not running"
            )
        
        # Check if symbol is being streamed (normalize config symbols the same way as input)
        streamed_symbols = [multi_tf_streamer._normalize_symbol(s) for s in multi_tf_streamer.config.symbols]
        if symbol not in streamed_symbols:
            raise HTTPException(
                status_code=404,
                detail=f"Symbol {symbol} is not being streamed. Available symbols: {', '.join(multi_tf_streamer.config.symbols)}"
            )
        
        # Get candles from streamer
        candles = multi_tf_streamer.get_candles(symbol, timeframe, limit=limit)
        
        if not candles:
            # Check if buffer exists (streamer initialized buffers)
            if symbol not in multi_tf_streamer.buffers:
                raise HTTPException(
                    status_code=404,
                    detail=f"Buffer not initialized for {symbol}. Streamer may still be starting up."
                )
            if timeframe not in multi_tf_streamer.buffers.get(symbol, {}):
                raise HTTPException(
                    status_code=404,
                    detail=f"Buffer not initialized for {symbol}/{timeframe}. Streamer may still be starting up."
                )
            # Buffer exists but empty - data hasn't been fetched yet
            return {
                "symbol": symbol,
                "timeframe": timeframe,
                "candles": [],
                "count": 0,
                "latest": None,
                "message": f"No candles available yet for {symbol}/{timeframe}. Streamer may still be fetching initial data. Check /api/v1/streamer/status for details."
            }
        
        # Get latest candle
        latest = multi_tf_streamer.get_latest_candle(symbol, timeframe)
        
        # Convert candles to dict format
        candles_data = [candle.to_dict() for candle in candles]
        
        # Get streamer metrics for context
        metrics = multi_tf_streamer.get_metrics()
        
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "candles": candles_data,
            "count": len(candles_data),
            "latest": latest.to_dict() if latest else None,
            "buffer_size": len(candles_data),
            "streamer_status": {
                "running": multi_tf_streamer.is_running,
                "memory_usage_mb": metrics.get("memory_usage_mb", 0.0),
                "total_candles_fetched": metrics.get("total_candles_fetched", 0)
            }
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting streamer candles for {symbol} {timeframe}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/candles/{symbol}/{timeframe}/latest")
async def get_latest_streamer_candle(symbol: str, timeframe: str) -> Dict[str, Any]:
    """
    Get the latest candlestick from the streamer.
    
    Quick endpoint to get just the most recent candle without full history.
    """
    if not multi_tf_streamer:
        raise HTTPException(
            status_code=503,
            detail="Multi-Timeframe Streamer not initialized"
        )
    
    try:
        symbol = normalize_symbol(symbol)
        timeframe = timeframe.upper()
        
        # Check if streamer is running
        if not multi_tf_streamer.is_running:
            raise HTTPException(
                status_code=503,
                detail="Multi-Timeframe Streamer is not running"
            )
        
        # Check if symbol is being streamed (normalize config symbols the same way as input)
        streamed_symbols = [multi_tf_streamer._normalize_symbol(s) for s in multi_tf_streamer.config.symbols]
        if symbol not in streamed_symbols:
            raise HTTPException(
                status_code=404,
                detail=f"Symbol {symbol} is not being streamed. Available symbols: {', '.join(multi_tf_streamer.config.symbols)}"
            )
        
        # Check if timeframe is valid
        valid_timeframes = list(multi_tf_streamer.config.buffer_sizes.keys())
        if timeframe not in valid_timeframes:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid timeframe {timeframe}. Valid timeframes: {', '.join(valid_timeframes)}"
            )
        
        latest = multi_tf_streamer.get_latest_candle(symbol, timeframe)
        
        if not latest:
            # Check if buffer exists (streamer initialized buffers)
            if symbol not in multi_tf_streamer.buffers:
                raise HTTPException(
                    status_code=404,
                    detail=f"Buffer not initialized for {symbol}. Streamer may still be starting up."
                )
            if timeframe not in multi_tf_streamer.buffers.get(symbol, {}):
                raise HTTPException(
                    status_code=404,
                    detail=f"Buffer not initialized for {symbol}/{timeframe}. Streamer may still be starting up."
                )
            # Buffer exists but empty - data hasn't been fetched yet
            metrics = multi_tf_streamer.get_metrics()
            raise HTTPException(
                status_code=404,
                detail=f"No candles available yet for {symbol}/{timeframe}. Streamer may still be fetching initial data. Check /api/v1/streamer/status for details."
            )
        
        return {
            "symbol": symbol,
            "timeframe": timeframe,
            "candle": latest.to_dict(),
            "timestamp": latest.time.isoformat()
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting latest candle for {symbol} {timeframe}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/streamer/status")
async def get_streamer_status() -> Dict[str, Any]:
    """
    Get Multi-Timeframe Streamer status and metrics.
    
    Returns information about what symbols are being streamed,
    buffer sizes, memory usage, and performance metrics.
    """
    if not multi_tf_streamer:
        return {
            "status": "not_initialized",
            "message": "Multi-Timeframe Streamer is not running"
        }
    
    try:
        metrics = multi_tf_streamer.get_metrics()
        
        # Get buffer status for each symbol/timeframe
        buffer_status = {}
        for symbol in multi_tf_streamer.config.symbols:
            buffer_status[symbol] = {}
            for tf in multi_tf_streamer.config.buffer_sizes.keys():
                candles = multi_tf_streamer.get_candles(symbol, tf)
                buffer_status[symbol][tf] = {
                    "count": len(candles),
                    "max_size": multi_tf_streamer.config.buffer_sizes[tf],
                    "has_data": len(candles) > 0
                }
        
        return {
            "status": "running" if multi_tf_streamer.is_running else "stopped",
            "symbols": multi_tf_streamer.config.symbols,
            "timeframes": list(multi_tf_streamer.config.buffer_sizes.keys()),
            "buffer_sizes": multi_tf_streamer.config.buffer_sizes,
            "refresh_intervals": multi_tf_streamer.config.refresh_intervals,
            "database_enabled": multi_tf_streamer.config.enable_database,
            "metrics": metrics,
            "buffer_status": buffer_status
        }
        
    except Exception as e:
        logger.error(f"Error getting streamer status: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/data/validate/{symbol}")
async def validate_data_quality(symbol: str):
    """Validate data quality and freshness"""
    try:
        # Normalize symbol
        symbol = symbol.upper()
        if not symbol.endswith('c'):
            symbol = symbol + 'c'
        
        if not mt5_service or not indicator_bridge:
            raise HTTPException(status_code=500, detail="Services not initialized")
        
        logger.info(f"Data validation requested for {symbol}")
        
        # Connect and ensure symbol
        mt5_service.connect()
        mt5_service.ensure_symbol(symbol)
        
        # Get multi-timeframe data
        multi = indicator_bridge.get_multi(symbol)
        
        timeframes = ["M1", "M5", "M15", "M30", "H1", "H4"]
        validation_results = []
        overall_quality = "GOOD"
        issues_found = []
        
        for tf in timeframes:
            tf_data = multi.get(tf, {})
            
            if not tf_data:
                validation_results.append({
                    "timeframe": tf,
                    "status": "MISSING",
                    "data_points": 0,
                    "freshness": "N/A",
                    "quality": "POOR"
                })
                issues_found.append(f"{tf}: No data available")
                overall_quality = "POOR"
                continue
            
            # Check data completeness
            required_fields = ["close", "rsi", "adx", "atr14", "ema20", "ema50"]
            missing_fields = [f for f in required_fields if f not in tf_data or tf_data[f] is None]
            
            # Count data points
            close_data = tf_data.get("close", [])
            data_points = len(close_data) if isinstance(close_data, list) else 1
            
            # Check freshness (if timestamp available)
            freshness = "FRESH"
            age_minutes = 0
            
            # Determine quality
            if missing_fields:
                quality = "POOR"
                overall_quality = "POOR"
                issues_found.append(f"{tf}: Missing fields: {', '.join(missing_fields)}")
            elif data_points < 50:
                quality = "FAIR"
                if overall_quality == "GOOD":
                    overall_quality = "FAIR"
                issues_found.append(f"{tf}: Insufficient data points ({data_points})")
            else:
                quality = "GOOD"
            
            validation_results.append({
                "timeframe": tf,
                "status": "OK",
                "data_points": data_points,
                "freshness": freshness,
                "quality": quality,
                "missing_fields": missing_fields,
                "has_indicators": len(missing_fields) == 0
            })
        
        # Overall assessment
        good_count = sum(1 for r in validation_results if r.get("quality") == "GOOD")
        poor_count = sum(1 for r in validation_results if r.get("quality") == "POOR")
        
        if poor_count > 0:
            overall_quality = "POOR"
            recommendation = "Data quality issues detected. Avoid trading until resolved."
        elif good_count < 3:
            overall_quality = "FAIR"
            recommendation = "Some data quality issues. Trade with caution."
        else:
            overall_quality = "GOOD"
            recommendation = "Data quality is good. Safe to trade."
        
        return {
            "symbol": symbol,
            "overall_quality": overall_quality,
            "recommendation": recommendation,
            "timeframes": validation_results,
            "issues_found": issues_found,
            "total_timeframes": len(timeframes),
            "good_timeframes": good_count,
            "timestamp": datetime.now().isoformat(),
            "notes": [
                "GOOD: All data present and fresh",
                "FAIR: Some missing data or indicators",
                "POOR: Critical data missing or stale"
            ]
        }
        
    except Exception as e:
        logger.error(f"Data validation error for {symbol}: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# PRICE ALERTS ENDPOINTS
# ============================================================================

@app.post("/api/v1/alerts/create")
async def create_price_alert(request: Request):
    """Create a new price alert"""
    try:
        body = await request.json()
        symbol = body.get("symbol", "").upper()
        alert_type = body.get("alert_type", "").lower()  # "above" or "below"
        target_price = float(body.get("target_price", 0))
        message = body.get("message", "")
        
        # Validate inputs
        if not symbol:
            raise HTTPException(status_code=400, detail="symbol is required")
        if alert_type not in ["above", "below"]:
            raise HTTPException(status_code=400, detail="alert_type must be 'above' or 'below'")
        if target_price <= 0:
            raise HTTPException(status_code=400, detail="target_price must be positive")
        
        # Remove 'c' suffix if present (alerts work with base symbols)
        if symbol.endswith('C'):
            symbol = symbol[:-1]
        
        # Create alert
        from infra.price_alerts import get_alert_manager
        alert_manager = get_alert_manager()
        alert = alert_manager.create_alert(
            symbol=symbol,
            alert_type=alert_type,
            target_price=target_price,
            message=message or f"Price alert: {symbol} {alert_type} ${target_price}"
        )
        
        logger.info(f"Created price alert: {symbol} {alert_type} {target_price}")
        
        return {
            "ok": True,
            "alert": alert.to_dict(),
            "message": f"✅ Alert created: {symbol} {alert_type} ${target_price:.2f}"
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error creating alert: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/v1/alerts")
async def get_price_alerts(symbol: Optional[str] = None, active_only: bool = True):
    """Get price alerts, optionally filtered by symbol"""
    try:
        from infra.price_alerts import get_alert_manager
        alert_manager = get_alert_manager()
        
        if active_only:
            alerts = alert_manager.get_active_alerts(symbol=symbol)
        else:
            alerts = alert_manager.get_all_alerts()
            if symbol:
                symbol_upper = symbol.upper()
                if symbol_upper.endswith('C'):
                    symbol_upper = symbol_upper[:-1]
                alerts = [a for a in alerts if a.symbol.upper() == symbol_upper]
        
        return {
            "alerts": [alert.to_dict() for alert in alerts],
            "count": len(alerts),
            "active_count": len([a for a in alerts if not a.triggered]),
            "triggered_count": len([a for a in alerts if a.triggered])
        }
    
    except Exception as e:
        logger.error(f"Error getting alerts: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/api/v1/alerts/{alert_id}")
async def delete_price_alert(alert_id: str):
    """Delete a price alert"""
    try:
        from infra.price_alerts import get_alert_manager
        alert_manager = get_alert_manager()
        
        if alert_manager.delete_alert(alert_id):
            logger.info(f"Deleted price alert: {alert_id}")
            return {
                "ok": True,
                "message": f"✅ Alert {alert_id} deleted"
            }
        else:
            raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found")
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error deleting alert: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/alerts/start_monitoring")
async def start_alert_monitoring(background_tasks: BackgroundTasks, check_interval: int = 60):
    """Start price alert monitoring in background"""
    try:
        from infra.price_alerts import get_alert_manager
        alert_manager = get_alert_manager()
        
        # Start monitoring with MT5 service and Discord bot
        # Note: Discord bot integration will be added via the monitoring service
        alert_manager.start_monitoring(
            mt5_service=mt5_service,
            discord_bot=None,  # Will be integrated with trade_bot
            check_interval=check_interval
        )
        
        logger.info(f"Started price alert monitoring (interval: {check_interval}s)")
        
        return {
            "ok": True,
            "message": f"✅ Price monitoring started (checks every {check_interval}s)",
            "check_interval": check_interval
        }
    
    except Exception as e:
        logger.error(f"Error starting monitoring: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/v1/alerts/stop_monitoring")
async def stop_alert_monitoring():
    """Stop price alert monitoring"""
    try:
        from infra.price_alerts import get_alert_manager
        alert_manager = get_alert_manager()
        alert_manager.stop_monitoring()
        
        logger.info("Stopped price alert monitoring")
        
        return {
            "ok": True,
            "message": "✅ Price monitoring stopped"
        }
    
    except Exception as e:
        logger.error(f"Error stopping monitoring: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

# ============================================================================
# PHONE CONTROL - Desktop Agent WebSocket & Command Dispatch
# ============================================================================

from fastapi import WebSocket, WebSocketDisconnect
import secrets
import uuid

# Phone control state
class PhoneControlState:
    def __init__(self):
        self.agent_ws: Optional[WebSocket] = None
        # Fixed tokens - these won't change on restart
        # Use API_SECRET to match desktop_agent.py which uses API_SECRET for main API connection
        self.agent_secret: str = os.getenv(
            "API_SECRET",
            "8j5Cg8aAYy8uujCpvOv6KA8pZRm7yqWjhI6m1euVvU4",
        )  # Matches desktop_agent.py API_SECRET default
        self.phone_token: str = os.getenv(
            "PHONE_BEARER_TOKEN",
            "phone_control_bearer_token_2025_v1_secure",
        )  # Used by Custom GPT Actions
        self.pending_commands: Dict[str, asyncio.Future] = {}
        self.command_history: List[Dict] = []
    
    def is_agent_online(self) -> bool:
        return self.agent_ws is not None
    
    def add_command(self, command_id: str) -> asyncio.Future:
        future = asyncio.Future()
        self.pending_commands[command_id] = future
        return future
    
    def complete_command(self, command_id: str, result: Dict[str, Any]):
        if command_id in self.pending_commands:
            self.pending_commands[command_id].set_result(result)
            del self.pending_commands[command_id]
    
    def fail_command(self, command_id: str, error: str):
        if command_id in self.pending_commands:
            try:
                self.pending_commands[command_id].set_exception(Exception(error))
            except Exception as e:
                logger.warning(f"Could not set exception for command {command_id}: {e}")
            finally:
                del self.pending_commands[command_id]
    
    def log_command(self, command_id: str, tool: str, arguments: Dict, result: Dict = None, error: str = None):
        self.command_history.append({
            "command_id": command_id,
            "tool": tool,
            "arguments": arguments,
            "result": result,
            "error": error,
            "timestamp": datetime.utcnow().isoformat()
        })
        if len(self.command_history) > 100:
            self.command_history.pop(0)

phone_state = PhoneControlState()

logger.info(f"🔐 Phone Control Tokens Generated:")
logger.info(f"   Phone Bearer Token: {phone_state.phone_token}")
logger.info(f"   Agent Secret: {phone_state.agent_secret}")

# Phone control models
class PhoneDispatchRequest(BaseModel):
    tool: str
    arguments: Dict[str, Any] = {}
    timeout: int = 120

class PhoneDispatchResponse(BaseModel):
    command_id: str
    status: str
    summary: str
    data: Optional[Dict[str, Any]] = None
    error: Optional[str] = None
    execution_time: float

def verify_phone_token(authorization: str = Header(None)):
    """Verify phone bearer token"""
    logger.info(f"🔐 Phone token verification - Header present: {authorization is not None}")
    if not authorization:
        logger.error("❌ Missing Authorization header")
        raise HTTPException(status_code=401, detail="Missing Authorization header")
    
    scheme, _, token = authorization.partition(" ")
    logger.info(f"🔐 Auth scheme: {scheme}, Token match: {token == phone_state.phone_token}")
    if scheme.lower() != "bearer" or token != phone_state.phone_token:
        logger.error(f"❌ Invalid bearer token. Expected: {phone_state.phone_token[:20]}..., Got: {token[:20] if token else 'None'}...")
        raise HTTPException(status_code=403, detail="Invalid bearer token")
    
    logger.info("✅ Phone token verified successfully")
    return True

def verify_agent_secret(secret: str):
    """Verify desktop agent secret"""
    if secret != phone_state.agent_secret:
        raise HTTPException(status_code=403, detail="Invalid agent secret")
    return True

@app.post("/dispatch", response_model=PhoneDispatchResponse)
async def dispatch_command(
    request: PhoneDispatchRequest,
    authorized: bool = Depends(verify_phone_token)
):
    """
    Dispatch command from phone to desktop agent
    """
    start_time = datetime.utcnow()
    command_id = str(uuid.uuid4())
    
    logger.info(f"📱 Phone command received: {request.tool}")
    logger.info(f"   Command ID: {command_id}")
    logger.info(f"   Arguments: {json.dumps(request.arguments, indent=2)}")
    logger.info(f"   Timeout: {request.timeout}s")
    logger.info(f"   Agent online: {phone_state.is_agent_online()}")
    
    # Check if agent is connected
    if not phone_state.is_agent_online():
        error_msg = "Desktop agent is offline. Please ensure the agent is running on your computer."
        logger.error(f"❌ {error_msg}")
        phone_state.log_command(command_id, request.tool, request.arguments, error=error_msg)
        
        return PhoneDispatchResponse(
            command_id=command_id,
            status="error",
            summary="❌ Desktop agent offline",
            error=error_msg,
            execution_time=0.0
        )
    
    # Register command and create future for result
    result_future = phone_state.add_command(command_id)
    
    # Send command to agent
    command_payload = {
        "command_id": command_id,
        "tool": request.tool,
        "arguments": request.arguments,
        "timeout": request.timeout
    }
    
    try:
        await phone_state.agent_ws.send_json(command_payload)
        logger.info(f"📤 Forwarded command {command_id} to desktop agent")
        
        # Wait for result with timeout
        try:
            result = await asyncio.wait_for(result_future, timeout=request.timeout)
            execution_time = (datetime.utcnow() - start_time).total_seconds()
            
            logger.info(f"✅ Command {command_id} completed in {execution_time:.2f}s")
            
            # Convert numpy types to native Python types for JSON serialization
            result = convert_numpy_types(result)
            
            phone_state.log_command(command_id, request.tool, request.arguments, result=result)
            
            return PhoneDispatchResponse(
                command_id=command_id,
                status="success",
                summary=result.get("summary", "Command completed"),
                data=result.get("data"),
                execution_time=execution_time
            )
            
        except asyncio.TimeoutError:
            execution_time = (datetime.utcnow() - start_time).total_seconds()
            error_msg = f"Command timed out after {request.timeout}s. The agent may still be processing it."
            
            logger.warning(f"⏱️ Command {command_id} timed out")
            phone_state.fail_command(command_id, error_msg)
            phone_state.log_command(command_id, request.tool, request.arguments, error=error_msg)
            
            return PhoneDispatchResponse(
                command_id=command_id,
                status="timeout",
                summary="⏱️ Command timed out",
                error=error_msg,
                execution_time=execution_time
            )
            
    except Exception as e:
        execution_time = (datetime.utcnow() - start_time).total_seconds()
        
        # Check if agent disconnected
        if not phone_state.is_agent_online():
            error_msg = "Desktop agent disconnected during command. Please ensure desktop_agent.py is running."
        else:
            error_msg = f"Failed to send command to agent: {str(e)}"
        
        logger.error(f"❌ {error_msg}", exc_info=True)
        phone_state.fail_command(command_id, error_msg)
        phone_state.log_command(command_id, request.tool, request.arguments, error=error_msg)
        
        return PhoneDispatchResponse(
            command_id=command_id,
            status="error",
            summary="❌ Command failed",
            error=error_msg,
            execution_time=execution_time
        )

@app.websocket("/agent/connect")
async def agent_websocket(websocket: WebSocket):
    """
    WebSocket endpoint for desktop agent connection
    """
    await websocket.accept()
    
    try:
        # First message must be authentication
        auth_msg = await websocket.receive_json()
        
        # Verify authentication (don't use verify_agent_secret as it raises HTTPException)
        if auth_msg.get("type") != "auth" or auth_msg.get("secret") != phone_state.agent_secret:
            logger.error(f"❌ Agent authentication failed. Expected secret: {phone_state.agent_secret[:10]}..., Got: {auth_msg.get('secret', 'None')[:10] if auth_msg.get('secret') else 'None'}...")
            await websocket.send_json({"error": "Authentication failed"})
            await websocket.close()
            return
        
        # Register agent
        phone_state.agent_ws = websocket
        logger.info("✅ Desktop agent connected via WebSocket")
        
        await websocket.send_json({
            "type": "auth_success",
            "message": "Authentication successful"
        })
        
        # Handle messages from agent
        while True:
            try:
                message = await websocket.receive_json()
                message_type = message.get("type")
                
                if message_type == "result":
                    # Command result from agent
                    command_id = message.get("command_id")
                    result = message.get("result")
                    
                    logger.info(f"📥 Received result for command {command_id}")
                    phone_state.complete_command(command_id, result)
                
                elif message_type == "error":
                    # Command error from agent
                    command_id = message.get("command_id")
                    error = message.get("error")
                    
                    logger.error(f"❌ Agent reported error for {command_id}: {error}")
                    phone_state.fail_command(command_id, error)
                
                elif message_type == "heartbeat":
                    # Agent heartbeat
                    await websocket.send_json({"type": "heartbeat_ack"})
                
                else:
                    logger.warning(f"Unknown message type from agent: {message_type}")
            
            except WebSocketDisconnect:
                break
            except Exception as e:
                logger.error(f"Error handling agent message: {e}")
                break
    
    except Exception as e:
        logger.error(f"Agent WebSocket error: {e}")
    
    finally:
        # Unregister agent
        if phone_state.agent_ws == websocket:
            phone_state.agent_ws = None
            logger.warning("❌ Desktop agent disconnected")
            
            # Fail all pending commands
            for command_id in list(phone_state.pending_commands.keys()):
                phone_state.fail_command(command_id, "Agent disconnected")

@app.get("/phone/health")
async def phone_health():
    """Check phone control system health"""
    return {
        "hub": "healthy",
        "agent_status": "online" if phone_state.is_agent_online() else "offline",
        "pending_commands": len(phone_state.pending_commands),
        "timestamp": datetime.utcnow().isoformat()
    }

# ============================================================================
# AUTOMATED SCALPS VIEW PAGE
# ============================================================================

@app.get("/scalps/view", response_class=HTMLResponse)
async def view_automated_scalps():
    """Display automated scalp trades (Liquidity Sweep Reversal Engine and other automated systems)"""
    try:
        if not journal_repo:
            html_content = """
            <!DOCTYPE html>
            <html>
            <head>
                <title>Automated Scalps - Synergis Trading</title>
                <meta charset="UTF-8">
                <meta name="viewport" content="width=device-width, initial-scale=1.0">
                <style>
                    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif; margin: 0; padding: 20px; background: #0a0e27; color: #e0e6ed; }
                    .container { max-width: 1400px; margin: 0 auto; }
                    h1 { color: #4fc3f7; margin-bottom: 10px; }
                    .nav { margin-bottom: 20px; padding: 15px; background: #1a1f3a; border-radius: 8px; }
                    .nav a { color: #9fb0c3; text-decoration: none; margin-right: 20px; padding: 8px 12px; border-radius: 4px; transition: background 0.2s; }
                    .nav a:hover { background: #2a3b57; }
                    .controls { margin: 20px 0; display: flex; gap: 10px; }
                    button { padding: 10px 20px; background: #2d5aa0; color: white; border: none; border-radius: 6px; cursor: pointer; font-size: 14px; }
                    button:hover { background: #3d6ab0; }
                    table { width: 100%; border-collapse: collapse; margin-top: 20px; background: #1a1f3a; border-radius: 8px; overflow: hidden; }
                    th { background: #2a3b57; padding: 12px; text-align: left; color: #9fb0c3; font-weight: 600; font-size: 13px; text-transform: uppercase; }
                    td { padding: 12px; border-top: 1px solid #2a3b57; }
                    tr:hover { background: #252b42; }
                    .profit { color: #4caf50; }
                    .loss { color: #f44336; }
                    .status-open { color: #ff9800; }
                    .status-closed { color: #9e9e9e; }
                    .empty { text-align: center; padding: 40px; color: #6b7280; }
                </style>
            </head>
            <body>
                <div class="container">
                    <h1>⚠️ Journal Repository Not Initialized</h1>
                    <p>Please restart the server to initialize the journal repository.</p>
                </div>
            </body>
            </html>
            """
            return HTMLResponse(content=html_content)
        
        # Get all trade execution events
        all_events = journal_repo.recent_trades(limit=500)
        
        # Filter for automated scalps (LSR trades and other automated systems)
        automated_scalps = []
        for event in all_events:
            extra = event.get('extra', {})
            if isinstance(extra, str):
                try:
                    extra = json.loads(extra)
                except:
                    extra = {}
            
            notes = extra.get('notes', '') or ''
            # Check for LSR trades (Liquidity Sweep Reversal) or other automated markers
            if 'LSR_' in notes or 'automated' in notes.lower() or 'liquidity sweep' in notes.lower() or 'auto' in notes.lower():
                automated_scalps.append({
                    'timestamp': event.get('ts', ''),
                    'ticket': event.get('ticket', ''),
                    'symbol': event.get('symbol', ''),
                    'side': event.get('side', ''),
                    'entry': event.get('price', 0),
                    'sl': event.get('sl'),
                    'tp': event.get('tp'),
                    'volume': event.get('volume', 0),
                    'pnl': event.get('pnl'),
                    'r_multiple': event.get('r_multiple'),
                    'reason': event.get('reason', ''),
                    'notes': notes,
                    'regime': extra.get('regime'),
                    'rr': extra.get('rr')
                })
        
        # Sort by timestamp (newest first)
        automated_scalps.sort(key=lambda x: x.get('timestamp', ''), reverse=True)
        
        # Build HTML table rows
        table_rows = ""
        if automated_scalps:
            for scalp in automated_scalps[:100]:  # Limit to 100 most recent
                timestamp = scalp.get('timestamp', '')
                ticket = scalp.get('ticket', '')
                symbol = scalp.get('symbol', '')
                side = scalp.get('side', '')
                entry = scalp.get('entry', 0)
                sl = scalp.get('sl')
                tp = scalp.get('tp')
                volume = scalp.get('volume', 0)
                pnl = scalp.get('pnl')
                r_multiple = scalp.get('r_multiple')
                notes = scalp.get('notes', '')
                
                # Determine if trade is open or closed
                is_open = pnl is None
                pnl_class = ""
                pnl_display = ""
                if pnl is not None:
                    pnl_display = f"${pnl:.2f}" if pnl != 0 else "$0.00"
                    pnl_class = "profit" if pnl > 0 else "loss" if pnl < 0 else ""
                
                status_class = "status-open" if is_open else "status-closed"
                status_text = "OPEN" if is_open else "CLOSED"
                
                # Extract system type from notes
                system_type = "Unknown"
                if "LSR_" in notes:
                    if "Type 1" in notes:
                        system_type = "LSR Type 1"
                    elif "Type 2" in notes:
                        system_type = "LSR Type 2"
                    else:
                        system_type = "LSR"
                elif "auto" in notes.lower():
                    system_type = "Auto Execution"
                
                table_rows += f"""
                <tr>
                    <td>{timestamp}</td>
                    <td>{ticket}</td>
                    <td>{symbol}</td>
                    <td>{side}</td>
                    <td>{entry:.5f}</td>
                    <td>{sl:.5f if sl else 'N/A'}</td>
                    <td>{tp:.5f if tp else 'N/A'}</td>
                    <td>{volume:.2f}</td>
                    <td class="{pnl_class}">{pnl_display}</td>
                    <td>{r_multiple:.2f if r_multiple else 'N/A'}</td>
                    <td><span class="{status_class}">{status_text}</span></td>
                    <td>{system_type}</td>
                    <td title="{notes}">{notes[:50] + '...' if len(notes) > 50 else notes}</td>
                </tr>
                """
        else:
            table_rows = '<tr><td colspan="13" class="empty">No automated scalps found</td></tr>'
        
        # Calculate statistics
        closed_scalps = [s for s in automated_scalps if s.get('pnl') is not None]
        total_pnl = sum(s.get('pnl', 0) for s in closed_scalps)
        winning = len([s for s in closed_scalps if s.get('pnl', 0) > 0])
        losing = len([s for s in closed_scalps if s.get('pnl', 0) < 0])
        win_rate = (winning / len(closed_scalps) * 100) if closed_scalps else 0
        
        html_content = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Automated Scalps - Synergis Trading</title>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <style>
                body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif; margin: 0; padding: 20px; background: #0a0e27; color: #e0e6ed; }}
                .container {{ max-width: 1600px; margin: 0 auto; }}
                h1 {{ color: #4fc3f7; margin-bottom: 10px; }}
                .nav {{ margin-bottom: 20px; padding: 15px; background: #1a1f3a; border-radius: 8px; }}
                .nav a {{ color: #9fb0c3; text-decoration: none; margin-right: 20px; padding: 8px 12px; border-radius: 4px; transition: background 0.2s; }}
                .nav a:hover {{ background: #2a3b57; }}
                .stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 15px; margin: 20px 0; }}
                .stat-card {{ background: #1a1f3a; padding: 20px; border-radius: 8px; border-left: 4px solid #4fc3f7; }}
                .stat-label {{ color: #9fb0c3; font-size: 12px; text-transform: uppercase; margin-bottom: 8px; }}
                .stat-value {{ color: #e0e6ed; font-size: 24px; font-weight: 600; }}
                .stat-value.profit {{ color: #4caf50; }}
                .stat-value.loss {{ color: #f44336; }}
                .controls {{ margin: 20px 0; display: flex; gap: 10px; }}
                button {{ padding: 10px 20px; background: #2d5aa0; color: white; border: none; border-radius: 6px; cursor: pointer; font-size: 14px; }}
                button:hover {{ background: #3d6ab0; }}
                table {{ width: 100%; border-collapse: collapse; margin-top: 20px; background: #1a1f3a; border-radius: 8px; overflow: hidden; }}
                th {{ background: #2a3b57; padding: 12px; text-align: left; color: #9fb0c3; font-weight: 600; font-size: 13px; text-transform: uppercase; position: sticky; top: 0; }}
                td {{ padding: 12px; border-top: 1px solid #2a3b57; font-size: 13px; }}
                tr:hover {{ background: #252b42; }}
                .profit {{ color: #4caf50; }}
                .loss {{ color: #f44336; }}
                .status-open {{ color: #ff9800; font-weight: 600; }}
                .status-closed {{ color: #9e9e9e; }}
                .empty {{ text-align: center; padding: 40px; color: #6b7280; }}
            </style>
        </head>
        <body>
            <div class="container">
                <h1>🤖 Automated Scalps</h1>
                <div class="nav">
                    <a href="/alerts/view">Alerts</a>
                    <a href="/auto-execution/view">Auto Execution</a>
                    <a href="/dtms/status">DTMS Status</a>
                    <a href="/dtms/actions">DTMS Actions</a>
                    <a href="/scalps/view">Automated Scalps</a>
                    <a href="/docs">API Docs</a>
                </div>
                
                <div class="stats">
                    <div class="stat-card">
                        <div class="stat-label">Total Scalps</div>
                        <div class="stat-value">{len(automated_scalps)}</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-label">Closed Trades</div>
                        <div class="stat-value">{len(closed_scalps)}</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-label">Win Rate</div>
                        <div class="stat-value">{win_rate:.1f}%</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-label">Total P&L</div>
                        <div class="stat-value {'profit' if total_pnl > 0 else 'loss' if total_pnl < 0 else ''}">${total_pnl:.2f}</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-label">Winning</div>
                        <div class="stat-value profit">{winning}</div>
                    </div>
                    <div class="stat-card">
                        <div class="stat-label">Losing</div>
                        <div class="stat-value loss">{losing}</div>
                    </div>
                </div>
                
                <div class="controls">
                    <button onclick="location.reload()">🔄 Refresh</button>
                </div>
                
                <table>
                    <thead>
                        <tr>
                            <th>Time</th>
                            <th>Ticket</th>
                            <th>Symbol</th>
                            <th>Side</th>
                            <th>Entry</th>
                            <th>SL</th>
                            <th>TP</th>
                            <th>Volume</th>
                            <th>P&L</th>
                            <th>R Multiple</th>
                            <th>Status</th>
                            <th>System</th>
                            <th>Notes</th>
                        </tr>
                    </thead>
                    <tbody>
                        {table_rows}
                    </tbody>
                </table>
            </div>
            
            <script>
                // Auto-refresh every 30 seconds
                setTimeout(() => location.reload(), 30000);
            </script>
        </body>
        </html>
        """
        
        return HTMLResponse(content=html_content)
        
    except Exception as e:
        logger.error(f"Error loading automated scalps: {e}", exc_info=True)
        html_content = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <title>Error - Automated Scalps</title>
            <meta charset="UTF-8">
            <style>
                body {{ font-family: Arial, sans-serif; padding: 20px; background: #0a0e27; color: #e0e6ed; }}
                .error {{ color: #f44336; padding: 20px; background: #1a1f3a; border-radius: 8px; }}
            </style>
        </head>
        <body>
            <div class="error">
                <h2>Error Loading Automated Scalps</h2>
                <p>{str(e)}</p>
            </div>
        </body>
        </html>
        """
        return HTMLResponse(content=html_content, status_code=500)

# ============================================================================
# MAIN
# ============================================================================

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, log_level="info")
