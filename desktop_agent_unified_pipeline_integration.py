"""
Desktop Agent Unified Pipeline Integration
Enhanced desktop agent with Unified Tick Pipeline data feeds
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Any, Optional, List
import json
import os
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

from unified_tick_pipeline_integration import get_unified_pipeline, get_pipeline_instance

logger = logging.getLogger(__name__)

class DesktopAgentUnifiedPipelineIntegration:
    """
    Enhanced Desktop Agent integration with Unified Tick Pipeline
    
    Features:
    - Real-time data from Unified Tick Pipeline
    - Multi-timeframe analysis integration
    - Enhanced volatility monitoring
    - Offset calibration integration
    - System coordination integration
    """
    
    def __init__(self):
        self.pipeline = None
        self.is_active = False
        
        # Desktop Agent state
        self.performance_metrics = {
            'analysis_requests': 0,
            'volatility_checks': 0,
            'offset_checks': 0,
            'system_health_checks': 0,
            'error_count': 0
        }
        
        logger.info("DesktopAgentUnifiedPipelineIntegration initialized")
    
    async def initialize(self) -> bool:
        """Initialize Desktop Agent with Unified Tick Pipeline"""
        try:
            logger.info("🔧 Initializing Desktop Agent with Unified Tick Pipeline...")
            
            # Get the unified pipeline (try both methods)
            self.pipeline = get_unified_pipeline() or get_pipeline_instance()
            if not self.pipeline:
                logger.error("❌ Unified Tick Pipeline not available")
                return False
            
            self.is_active = True
            logger.info("✅ Desktop Agent Unified Pipeline integration initialized")
            return True
            
        except Exception as e:
            logger.error(f"❌ Failed to initialize Desktop Agent Unified Pipeline integration: {e}")
            return False
    
    async def stop(self) -> bool:
        """Stop Desktop Agent integration"""
        try:
            logger.info("🛑 Stopping Desktop Agent Unified Pipeline integration...")
            self.is_active = False
            logger.info("✅ Desktop Agent Unified Pipeline integration stopped")
            return True
            
        except Exception as e:
            logger.error(f"❌ Error stopping Desktop Agent Unified Pipeline integration: {e}")
            return False
    
    # Enhanced analysis tools
    async def get_enhanced_symbol_analysis(self, symbol: str) -> Dict[str, Any]:
        """Get enhanced symbol analysis using Unified Tick Pipeline data"""
        try:
            if not self.pipeline:
                return {'error': 'Unified Tick Pipeline not available'}
            
            # Get latest tick data
            tick_data = await self.pipeline.get_tick_data(symbol, limit=1)
            if not tick_data.get('success'):
                return {'error': 'Failed to get tick data'}
            
            # Get volatility analysis
            volatility_data = await self.pipeline.get_volatility_analysis(symbol)
            volatility_info = volatility_data.get('data', {}) if volatility_data.get('success') else {}
            
            # Get offset calibration
            offset_data = await self.pipeline.get_offset_calibration(symbol)
            offset_info = offset_data.get('data', {}) if offset_data.get('success') else {}
            
            # Get M5 candles
            m5_data = await self.pipeline.get_m5_candles(symbol, limit=10)
            m5_info = m5_data.get('data', []) if m5_data.get('success') else []
            
            # Get system health
            health_data = await self.pipeline.get_system_health()
            health_info = health_data.get('data', {}) if health_data.get('success') else {}
            
            # Compile enhanced analysis
            analysis = {
                'symbol': symbol,
                'timestamp': datetime.now(timezone.utc).isoformat(),
                'tick_data': tick_data.get('data', [])[0] if tick_data.get('data') else {},
                'volatility': volatility_info,
                'offset_calibration': offset_info,
                'm5_candles': m5_info,
                'system_health': health_info,
                'enhanced_features': {
                    'real_time_data': True,
                    'volatility_monitoring': volatility_info.get('is_high_volatility', False),
                    'offset_within_threshold': offset_info.get('within_threshold', True),
                    'system_status': health_info.get('system_coordination', {}).get('current_state', 'unknown')
                }
            }
            
            self.performance_metrics['analysis_requests'] += 1
            return analysis
            
        except Exception as e:
            logger.error(f"❌ Error getting enhanced symbol analysis for {symbol}: {e}")
            self.performance_metrics['error_count'] += 1
            return {'error': str(e)}
    
    async def get_volatility_analysis(self, symbol: str) -> Dict[str, Any]:
        """Get volatility analysis for a symbol"""
        try:
            if not self.pipeline:
                return {'error': 'Unified Tick Pipeline not available'}
            
            volatility_data = await self.pipeline.get_volatility_analysis(symbol)
            if volatility_data.get('success'):
                self.performance_metrics['volatility_checks'] += 1
                return volatility_data
            else:
                return {'error': 'Failed to get volatility analysis'}
                
        except Exception as e:
            logger.error(f"❌ Error getting volatility analysis for {symbol}: {e}")
            self.performance_metrics['error_count'] += 1
            return {'error': str(e)}
    
    async def get_offset_calibration(self, symbol: str) -> Dict[str, Any]:
        """Get offset calibration for a symbol"""
        try:
            if not self.pipeline:
                return {'error': 'Unified Tick Pipeline not available'}
            
            offset_data = await self.pipeline.get_offset_calibration(symbol)
            if offset_data.get('success'):
                self.performance_metrics['offset_checks'] += 1
                return offset_data
            else:
                return {'error': 'Failed to get offset calibration'}
                
        except Exception as e:
            logger.error(f"❌ Error getting offset calibration for {symbol}: {e}")
            self.performance_metrics['error_count'] += 1
            return {'error': str(e)}
    
    async def get_system_health(self) -> Dict[str, Any]:
        """Get system health status"""
        try:
            if not self.pipeline:
                return {'error': 'Unified Tick Pipeline not available'}
            
            health_data = await self.pipeline.get_system_health()
            if health_data.get('success'):
                self.performance_metrics['system_health_checks'] += 1
                return health_data
            else:
                return {'error': 'Failed to get system health'}
                
        except Exception as e:
            logger.error(f"❌ Error getting system health: {e}")
            self.performance_metrics['error_count'] += 1
            return {'error': str(e)}
    
    def get_pipeline_status(self) -> Dict[str, Any]:
        """Get Unified Tick Pipeline status"""
        try:
            if not self.pipeline:
                return {'error': 'Unified Tick Pipeline not available'}
            
            status_data = self.pipeline.get_pipeline_status()
            return status_data
            
        except Exception as e:
            logger.error(f"❌ Error getting pipeline status: {e}")
            self.performance_metrics['error_count'] += 1
            return {'error': str(e)}
    
    def get_status(self) -> Dict[str, Any]:
        """Get Desktop Agent integration status"""
        return {
            'is_active': self.is_active,
            'pipeline_available': self.pipeline is not None,
            'performance_metrics': self.performance_metrics
        }

# Global instance
_desktop_agent_unified_integration: Optional[DesktopAgentUnifiedPipelineIntegration] = None

async def initialize_desktop_agent_unified_pipeline() -> bool:
    """Initialize Desktop Agent with Unified Tick Pipeline"""
    global _desktop_agent_unified_integration
    
    try:
        logger.info("🚀 Initializing Desktop Agent with Unified Tick Pipeline...")
        
        _desktop_agent_unified_integration = DesktopAgentUnifiedPipelineIntegration()
        success = await _desktop_agent_unified_integration.initialize()
        
        if success:
            logger.info("✅ Desktop Agent Unified Pipeline integration completed successfully")
            return True
        else:
            logger.error("❌ Desktop Agent Unified Pipeline integration failed")
            return False
            
    except Exception as e:
        logger.error(f"❌ Error initializing Desktop Agent Unified Pipeline: {e}")
        return False

async def stop_desktop_agent_unified_pipeline() -> bool:
    """Stop Desktop Agent Unified Pipeline integration"""
    global _desktop_agent_unified_integration
    
    try:
        if _desktop_agent_unified_integration:
            return await _desktop_agent_unified_integration.stop()
        return True
        
    except Exception as e:
        logger.error(f"❌ Error stopping Desktop Agent Unified Pipeline: {e}")
        return False

def get_desktop_agent_unified_integration() -> Optional[DesktopAgentUnifiedPipelineIntegration]:
    """Get the Desktop Agent Unified Pipeline integration instance"""
    return _desktop_agent_unified_integration

# Enhanced Desktop Agent tools that use the Unified Pipeline
async def tool_enhanced_symbol_analysis(args: Dict[str, Any]) -> Dict[str, Any]:
    """Enhanced symbol analysis using Unified Tick Pipeline data"""
    integration = get_desktop_agent_unified_integration()
    if not integration:
        return {'error': 'Desktop Agent Unified Pipeline integration not available'}
    
    symbol = args.get('symbol')
    if not symbol:
        return {'error': 'Symbol is required'}
    
    analysis = await integration.get_enhanced_symbol_analysis(symbol)
    return analysis

async def tool_volatility_analysis(args: Dict[str, Any]) -> Dict[str, Any]:
    """Get volatility analysis using Unified Tick Pipeline data"""
    integration = get_desktop_agent_unified_integration()
    if not integration:
        return {'error': 'Desktop Agent Unified Pipeline integration not available'}
    
    symbol = args.get('symbol')
    if not symbol:
        return {'error': 'Symbol is required'}
    
    analysis = await integration.get_volatility_analysis(symbol)
    return analysis

async def tool_offset_calibration(args: Dict[str, Any]) -> Dict[str, Any]:
    """Get offset calibration using Unified Tick Pipeline data"""
    integration = get_desktop_agent_unified_integration()
    if not integration:
        return {'error': 'Desktop Agent Unified Pipeline integration not available'}
    
    symbol = args.get('symbol')
    if not symbol:
        return {'error': 'Symbol is required'}
    
    calibration = await integration.get_offset_calibration(symbol)
    return calibration

async def tool_system_health(args: Dict[str, Any]) -> Dict[str, Any]:
    """Get system health using Unified Tick Pipeline data"""
    integration = get_desktop_agent_unified_integration()
    if not integration:
        return {'error': 'Desktop Agent Unified Pipeline integration not available'}
    
    health = await integration.get_system_health()
    return health

async def tool_pipeline_status(args: Dict[str, Any]) -> Dict[str, Any]:
    """Get Unified Tick Pipeline status"""
    integration = get_desktop_agent_unified_integration()
    if not integration:
        return {'error': 'Desktop Agent Unified Pipeline integration not available'}
    
    status = integration.get_pipeline_status()
    return status

async def tool_dtms_status(args: Dict[str, Any]) -> Dict[str, Any]:
    """Get DTMS system status"""
    integration = get_desktop_agent_unified_integration()
    if not integration:
        return {'error': 'Desktop Agent Unified Pipeline integration not available'}
    
    # Get DTMS status from the pipeline
    if integration.pipeline:
        try:
            from dtms_unified_pipeline_integration import get_dtms_unified_integration
            dtms_integration = get_dtms_unified_integration()
            if dtms_integration:
                status = dtms_integration.get_status()
                return {
                    'success': True,
                    'data': status
                }
            else:
                return {'success': False, 'error': 'DTMS integration not available'}
        except Exception as e:
            return {'success': False, 'error': f'DTMS status error: {e}'}
    else:
        return {'success': False, 'error': 'Pipeline not available'}

async def tool_dtms_trade_info(args: Dict[str, Any]) -> Dict[str, Any]:
    """Get DTMS trade information"""
    integration = get_desktop_agent_unified_integration()
    if not integration:
        return {'error': 'Desktop Agent Unified Pipeline integration not available'}
    
    # Get DTMS trade info from the pipeline
    if integration.pipeline:
        try:
            from dtms_unified_pipeline_integration import get_dtms_unified_integration
            dtms_integration = get_dtms_unified_integration()
            if dtms_integration:
                trade_info = dtms_integration.get_trade_status(args.get('ticket'))
                return {
                    'success': True,
                    'data': trade_info
                }
            else:
                return {'success': False, 'error': 'DTMS integration not available'}
        except Exception as e:
            return {'success': False, 'error': f'DTMS trade info error: {e}'}
    else:
        return {'success': False, 'error': 'Pipeline not available'}

async def tool_dtms_action_history(args: Dict[str, Any]) -> Dict[str, Any]:
    """Get DTMS action history"""
    integration = get_desktop_agent_unified_integration()
    if not integration:
        return {'error': 'Desktop Agent Unified Pipeline integration not available'}
    
    # Get DTMS action history from the pipeline
    if integration.pipeline:
        try:
            from dtms_unified_pipeline_integration import get_dtms_unified_integration
            dtms_integration = get_dtms_unified_integration()
            if dtms_integration:
                action_history = dtms_integration.get_action_history(args.get('ticket'))
                return {
                    'success': True,
                    'data': action_history
                }
            else:
                return {'success': False, 'error': 'DTMS integration not available'}
        except Exception as e:
            return {'success': False, 'error': f'DTMS action history error: {e}'}
    else:
        return {'success': False, 'error': 'Pipeline not available'}
