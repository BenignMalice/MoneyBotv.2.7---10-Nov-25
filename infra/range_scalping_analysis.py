"""
Range Scalping Analysis Tool
Main analysis function for range scalping opportunities.
"""

import logging
from typing import Dict, Optional, Any, List
from datetime import datetime

from infra.range_boundary_detector import RangeBoundaryDetector, RangeStructure
from infra.range_scalping_risk_filters import RangeScalpingRiskFilters
from infra.range_scalping_scorer import RangeScalpingScorer
from infra.session_analyzer import SessionAnalyzer
from infra.indicator_bridge import IndicatorBridge
from config.range_scalping_config_loader import load_range_scalping_config, load_rr_config

logger = logging.getLogger(__name__)


def _detect_rejection_wick(
    recent_candles: List[Dict[str, Any]],
    range_high: float,
    range_low: float,
    atr: float
) -> bool:
    """
    Detect rejection wick pattern near range boundaries.
    
    Pattern: Long wick above/below body near range edge, price closes inside range.
    
    Args:
        recent_candles: List of candle dicts with 'high', 'low', 'open', 'close'
        range_high: Upper range boundary
        range_low: Lower range boundary
        atr: Average True Range for tolerance calculation
    
    Returns:
        True if rejection wick detected, False otherwise
    """
    if not recent_candles or len(recent_candles) < 2:
        return False
    
    if atr <= 0:
        return False
    
    # Check last 2-3 candles
    tolerance = atr * 0.15  # 0.15 ATR tolerance for "near" range edge
    
    for candle in recent_candles[-3:]:
        high = candle.get('high', 0)
        low = candle.get('low', 0)
        open_price = candle.get('open', 0)
        close = candle.get('close', 0)
        
        if high <= 0 or low <= 0:
            continue
        
        body_top = max(open_price, close)
        body_bottom = min(open_price, close)
        upper_wick = high - body_top
        lower_wick = body_bottom - low
        body_size = abs(close - open_price)
        
        # Skip if body is too large (not a rejection pattern)
        if body_size <= 0:
            continue
        
        # Upper rejection: Long upper wick near range_high, closes inside
        if (abs(high - range_high) <= tolerance and
            upper_wick > body_size * 1.5 and  # Wick > 1.5x body
            close < range_high):
            logger.debug(f"Rejection wick detected: upper wick {upper_wick:.2f} > body {body_size:.2f} × 1.5 near range_high")
            return True
        
        # Lower rejection: Long lower wick near range_low, closes inside
        if (abs(low - range_low) <= tolerance and
            lower_wick > body_size * 1.5 and  # Wick > 1.5x body
            close > range_low):
            logger.debug(f"Rejection wick detected: lower wick {lower_wick:.2f} > body {body_size:.2f} × 1.5 near range_low")
            return True
    
    return False


async def analyse_range_scalp_opportunity(
    symbol: str,
    strategy_filter: Optional[str] = None,
    check_risk_filters: bool = True,
    market_data: Optional[Dict] = None,
    indicators: Optional[Dict] = None
) -> Dict[str, Any]:
    """
    Analyse range scalping opportunities for a symbol.
    
    Follows the execution flow pipeline:
    1. Range Detection Layer
    2. Data Quality Validation
    3. Risk Filtering Layer
    4. Strategy Scoring Layer
    5. Return analysis results
    
    Args:
        symbol: Trading symbol
        strategy_filter: Optional strategy name to focus on
        check_risk_filters: Whether to apply risk mitigation (default: true)
        market_data: Pre-fetched market data (optional)
        indicators: Pre-calculated indicators (optional)
    
    Returns:
        Analysis results with range structure, risk checks, top strategy, warnings
    """
    try:
        # Load configurations
        config = load_range_scalping_config()
        rr_config = load_rr_config()
        
        # Check if range scalping is enabled
        if not config.get("enabled", False):
            return {
                "range_detected": False,
                "error": "Range scalping is disabled in configuration",
                "warnings": ["Range scalping system is disabled"]
            }
        
        # Initialize components
        range_detector = RangeBoundaryDetector()
        # Pass mt5_service if available (from desktop_agent context)
        mt5_service = market_data.get("mt5_service") if market_data else None
        risk_filters = RangeScalpingRiskFilters(config, mt5_service=mt5_service)
        scorer = RangeScalpingScorer(config, rr_config)
        session_analyzer = SessionAnalyzer()
        bridge = IndicatorBridge()
        
        # Normalize symbol
        symbol_normalized = symbol if symbol.endswith('c') else f"{symbol}c"
        
        # Fetch M15 candles if not provided (needed for dynamic range detection)
        candles_df = None
        if market_data and "m15_df" in market_data:
            candles_df = market_data.get("m15_df")
        else:
            # Fetch it ourselves
            try:
                all_timeframe_data = bridge.get_multi(symbol_normalized)
                m15_data = all_timeframe_data.get("M15")
                if m15_data and m15_data.get("df") is not None:
                    candles_df = m15_data.get("df")
            except Exception as e:
                logger.debug(f"Could not fetch M15 candles: {e}")
        
        # Get session info
        session_info = session_analyzer.get_current_session()
        session_name = session_info.get("name", "").lower()
        
        # Calculate session start time for filtering candles
        from datetime import datetime, timezone, timedelta
        now_utc = datetime.now(timezone.utc)
        utc_hour = now_utc.hour
        
        # Determine session start hour based on current hour (matching desktop_agent.py logic)
        session_start_hour = None
        if 0 <= utc_hour < 8:
            session_start_hour = 0  # Asian session
        elif 8 <= utc_hour < 13:
            session_start_hour = 8  # London session
        elif 13 <= utc_hour < 16:
            session_start_hour = 13  # Overlap (use overlap start)
        elif 16 <= utc_hour < 20:
            session_start_hour = 13  # NY session (started at overlap)
        else:  # 20-24 (Late NY)
            session_start_hour = 13  # Late NY, still part of NY session
        
        # Calculate session_start datetime
        session_start_time = None
        if session_start_hour is not None:
            today = now_utc.date()
            session_start_time = datetime.combine(today, datetime.min.time()).replace(
                hour=session_start_hour, minute=0, second=0, tzinfo=timezone.utc
            )
            # If current hour < session_start_hour, session started yesterday
            if session_start_hour > utc_hour:
                session_start_time = session_start_time - timedelta(days=1)
        
        # Get session adjustments from RR config
        session_adjustments = rr_config.get("session_adjustments", {}).get(session_name, {})
        
        # ========== STEP 1: RANGE DETECTION ==========
        logger.info(f"🔍 Detecting range for {symbol_normalized}...")
        
        range_data = None
        range_detected = False
        
        # Get required data from market_data
        session_high = market_data.get("session_high") if market_data else None
        session_low = market_data.get("session_low") if market_data else None
        pdh = market_data.get("pdh") if market_data else None
        pdl = market_data.get("pdl") if market_data else None
        vwap = market_data.get("vwap") if market_data else None
        atr = market_data.get("atr") if market_data else market_data.get("atr_5m") if market_data else None
        
        # Log what we received for debugging
        logger.debug(f"Range detection inputs for {symbol_normalized}:")
        logger.debug(f"   → session_high: {session_high}, session_low: {session_low}")
        logger.debug(f"   → pdh: {pdh}, pdl: {pdl}")
        logger.debug(f"   → vwap: {vwap}, atr: {atr}")
        logger.debug(f"   → candles_df: {'✅' if candles_df is not None and not (hasattr(candles_df, 'empty') and candles_df.empty) else '❌ None/Empty'}")
        logger.debug(f"   → session_start_time: {session_start_time}")
        
        # Try session range first
        try:
            if session_high is not None and session_low is not None:
                # Pass M15 DataFrame for touch count calculation
                m15_df = market_data.get("m15_df") if market_data else None
                range_data = range_detector.detect_range(
                    symbol=symbol_normalized,
                    timeframe="M15",
                    range_type="session",
                    candles_df=m15_df,  # Pass DataFrame for touch counting
                    session_high=session_high,
                    session_low=session_low,
                    vwap=vwap,
                    atr=atr,
                    session_start_time=session_start_time  # Filter candles to current session only
                )
                
                if range_data:
                    range_detected = True
                    logger.info(f"✅ Session range detected: {range_data.range_low:.2f} - {range_data.range_high:.2f}")
            else:
                logger.debug(f"Skipping session range: session_high={session_high}, session_low={session_low}")
        except Exception as e:
            logger.warning(f"Session range detection failed: {e}", exc_info=True)
        
        # Fallback to daily range
        if not range_data:
            try:
                if pdh is not None and pdl is not None:
                    range_data = range_detector.detect_range(
                        symbol=symbol_normalized,
                        timeframe="M15",
                        range_type="daily",
                        pdh=pdh,
                        pdl=pdl,
                        vwap=vwap,
                        atr=atr
                    )
                    if range_data:
                        range_detected = True
                        logger.info(f"✅ Daily range detected: {range_data.range_low:.2f} - {range_data.range_high:.2f}")
                else:
                    logger.debug(f"Skipping daily range: pdh={pdh}, pdl={pdl}")
            except Exception as e:
                logger.warning(f"Daily range detection failed: {e}", exc_info=True)
        
        # Fallback to dynamic range
        if not range_data:
            try:
                # Log candles_df status for debugging
                if candles_df is None:
                    logger.warning(f"⚠️ candles_df is None for dynamic range detection")
                elif hasattr(candles_df, 'empty') and candles_df.empty:
                    logger.warning(f"⚠️ candles_df is empty for dynamic range detection")
                elif hasattr(candles_df, '__len__'):
                    logger.debug(f"candles_df has {len(candles_df)} rows for dynamic range detection")
                
                range_data = range_detector.detect_range(
                    symbol=symbol_normalized,
                    timeframe="M15",
                    range_type="dynamic",
                    candles_df=candles_df,
                    vwap=vwap,
                    atr=atr
                )
                if range_data:
                    range_detected = True
                    logger.info(f"✅ Dynamic range detected: {range_data.range_low:.2f} - {range_data.range_high:.2f}")
            except Exception as e:
                logger.warning(f"Dynamic range detection failed: {e}", exc_info=True)
        
        if not range_detected or not range_data:
            return {
                "range_detected": False,
                "error": "No valid range detected",
                "warnings": ["Unable to detect range structure - market may be trending or data insufficient"]
            }
        
        # ========== STEP 2: DATA QUALITY VALIDATION ==========
        data_quality_warnings = []
        if check_risk_filters:
            logger.info(f"🔍 Checking data quality for {symbol_normalized}...")
            
            required_sources = ["mt5_candles", "vwap"]
            # Pass VWAP from market_data if available (assumes it's fresh)
            vwap_value = market_data.get("vwap") if market_data else None
            all_available, quality_report, warnings = risk_filters.check_data_quality(
                symbol=symbol_normalized,
                required_sources=required_sources,
                vwap_value=vwap_value  # Pass freshly calculated VWAP
            )
            
            data_quality_warnings.extend(warnings)
            
            # Note: Don't block analysis if data quality fails - just warn
            # The risk filters will handle blocking trades
        
        # ========== STEP 3: RISK FILTERING LAYER ==========
        if check_risk_filters:
            logger.info(f"🔍 Applying risk filters for {symbol_normalized}...")
            
            current_price = market_data.get("current_price", 0) if market_data else 0
            if current_price <= 0:
                logger.warning(f"Invalid current_price: {current_price} for {symbol_normalized}")
                current_price = range_data.range_mid  # Fallback to range mid
            
            effective_atr = risk_filters.calculate_effective_atr(
                atr_5m=market_data.get("atr_5m", 0) if market_data else 0,
                bb_width=market_data.get("bb_width", 0) if market_data else 0,
                price_mid=range_data.range_mid
            )
            
            # 3-Confluence Rule
            range_width = range_data.range_high - range_data.range_low
            price_position = (current_price - range_data.range_low) / range_width if range_width > 0 else 0.5
            
            # Get RSI and check for extremes
            rsi = indicators.get("rsi", 50) if indicators else 50
            rsi_extreme = (rsi < 30) or (rsi > 70)
            
            # Check order flow signal
            order_flow_signal = market_data.get("order_flow", {}).get("signal", "NEUTRAL") if market_data else "NEUTRAL"
            tape_pressure = order_flow_signal in ["BULLISH", "BEARISH"]
            
            # Detect rejection wick from recent candles
            recent_candles = market_data.get("recent_candles", []) if market_data else []
            rejection_wick = _detect_rejection_wick(
                recent_candles=recent_candles,
                range_high=range_data.range_high,
                range_low=range_data.range_low,
                atr=effective_atr
            )
            
            signals = {
                "rsi": rsi,
                "rsi_extreme": rsi_extreme,
                "rejection_wick": rejection_wick,  # Now calculated from candle analysis
                "tape_pressure": tape_pressure,
                "at_pdh": abs(current_price - range_data.range_high) < (effective_atr * 0.1) if effective_atr > 0 else False,
                "at_pdl": abs(current_price - range_data.range_low) < (effective_atr * 0.1) if effective_atr > 0 else False
            }
            
            confluence_score, component_scores, missing_components = risk_filters.check_3_confluence_rule_weighted(
                range_data=range_data,
                price_position=price_position,
                signals=signals,
                atr=effective_atr
            )
            
            # Calculate VWAP momentum for false range detection
            vwap_slope_pct_atr = risk_filters.calculate_vwap_momentum(
                vwap_values=[range_data.range_mid] * 5,  # Simplified - would need actual VWAP history
                atr=effective_atr,
                price_mid=range_data.range_mid
            )
            
            # Check false range
            is_false_range, false_range_flags = risk_filters.detect_false_range(
                range_data=range_data,
                volume_trend=market_data.get("volume_trend", {}) if market_data else {},
                candles_df=candles_df,  # Pass DataFrame if available
                vwap_slope_pct_atr=vwap_slope_pct_atr,  # Fixed parameter name
                cvd_data={}  # Would need CVD calculation
            )
            
            # Reuse VWAP momentum for range validity check (already calculated above)
            
            # Calculate BB width expansion (would need historical BB width)
            bb_width_expansion = None  # Would need historical comparison
            
            # Check range validity
            range_valid, invalidation_signals = risk_filters.check_range_validity(
                range_data=range_data,
                current_price=current_price,
                recent_candles=market_data.get("recent_candles", []) if market_data else [],
                vwap_slope_pct_atr=vwap_slope_pct_atr,
                bb_width_expansion=bb_width_expansion,
                candles_df_m15=candles_df,
                atr_m15=effective_atr
            )
            
            # Session filters
            session_allows, session_reason = risk_filters.check_session_filters(
                current_time=None,  # Uses current time by default
                broker_timezone_offset_hours=config.get("broker_timezone", {}).get("offset_hours", 0)
            )
            
            # Trade activity criteria
            # Calculate price deviation (absolute distance from VWAP/range_mid)
            price_deviation = abs(current_price - range_data.range_mid)
            
            # Get volume data
            volume_current = market_data.get("volume_current", 0) if market_data else 0
            volume_1h_avg = market_data.get("volume_1h_avg", 0) if market_data else 0
            
            # If no volume data available, use fallback values (skip volume check)
            if volume_current == 0 and volume_1h_avg == 0:
                # No volume data - set to default to skip volume ratio check
                volume_current = 100
                volume_1h_avg = 100  # Ratio = 1.0, will pass volume check
                logger.debug(f"No volume data available for {symbol_normalized}, using fallback")
            
            # For cooldown: if no previous trades, set to large value to skip check
            # (In production, this would query trade history)
            minutes_since_last_trade = 999  # Skip cooldown if no trade tracking available
            
            trade_activity_sufficient, activity_failures = risk_filters.check_trade_activity_criteria(
                symbol=symbol_normalized,
                volume_current=volume_current,
                volume_1h_avg=volume_1h_avg,
                price_deviation_from_vwap=price_deviation,
                atr=effective_atr,
                minutes_since_last_trade=minutes_since_last_trade,
                upcoming_news=[]  # Would need news check
            )
            
            # Nested range alignment (if available)
            nested_aligned = True  # Simplified
            nested_reason = "Nested range check not implemented"
            
            # Check if all risk filters pass
            risk_passed = (
                confluence_score >= 80 and
                not is_false_range and
                range_valid and
                session_allows and
                trade_activity_sufficient
            )
            
            risk_checks = {
                "3_confluence_passed": confluence_score >= 80,
                "confluence_score": confluence_score,
                "component_scores": component_scores,
                "missing_components": missing_components,
                "false_range_detected": is_false_range,
                "false_range_flags": false_range_flags,
                "range_valid": range_valid,
                "invalidation_signals": invalidation_signals,
                "session_allows_trading": session_allows,
                "session_reason": session_reason,
                "trade_activity_sufficient": trade_activity_sufficient,
                "activity_failures": activity_failures,
                "nested_ranges_aligned": nested_aligned,
                "risk_passed": risk_passed
            }
            
            # NOTE: Even if risk filters fail, we still score strategies
            # to show what WOULD be available if conditions improved
            # This provides better feedback to the user
            if not risk_passed:
                warnings_list = []
                if confluence_score < 80:
                    warnings_list.append(f"3-confluence score too low: {confluence_score}/100 (required: 80+)")
                if is_false_range:
                    warnings_list.append(f"False range detected: {', '.join(false_range_flags)}")
                if not range_valid:
                    warnings_list.append(f"Range invalidated: {', '.join(invalidation_signals)}")
                if not session_allows:
                    warnings_list.append(f"Session filter blocked: {session_reason}")
                if not trade_activity_sufficient:
                    warnings_list.append(f"Trade activity insufficient: {', '.join(activity_failures)}")
                
                # Store warnings but continue to strategy scoring
                data_quality_warnings.extend(warnings_list)
        
        else:
            risk_checks = {
                "risk_filters_skipped": True
            }
        
        # ========== STEP 4: STRATEGY SCORING LAYER ==========
        logger.info(f"🔍 Scoring strategies for {symbol_normalized}...")
        
        # Get ADX for dynamic weighting
        adx_h1 = indicators.get("adx_h1", 20) if indicators else 20
        
        # Prepare market data for scorer
        scorer_market_data = {
            "current_price": current_price,
            "indicators": indicators or {},
            "effective_atr": effective_atr,
            "pdh": market_data.get("pdh") if market_data else None,
            "pdl": market_data.get("pdl") if market_data else None,
            "volume_current": market_data.get("volume_current", 0) if market_data else 0,
            "volume_1h_avg": market_data.get("volume_1h_avg", 0) if market_data else 0,
            "recent_candles": market_data.get("recent_candles", []) if market_data else [],
            "order_flow": market_data.get("order_flow", {}) if market_data else {},
            "session_adjustments": session_adjustments,
            "adx_h1": adx_h1
        }
        
        # Score all strategies
        scored_strategies = scorer.score_all_strategies(
            symbol=symbol_normalized,
            range_data=range_data,
            market_data=scorer_market_data,
            session_info=session_info,
            adx_h1=adx_h1
        )
        
        # Filter by strategy_filter if provided
        if strategy_filter and scored_strategies:
            scored_strategies = [s for s in scored_strategies if s.entry_signal.strategy_name == strategy_filter]
        
        # Get top strategy
        top_strategy = None
        if scored_strategies:
            top_score = scored_strategies[0]
            entry_signal = top_score.entry_signal
            
            top_strategy = {
                "name": entry_signal.strategy_name,
                "direction": entry_signal.direction,
                "entry_price": entry_signal.entry_price,
                "stop_loss": entry_signal.stop_loss,
                "take_profit": entry_signal.take_profit,
                "r_r_ratio": entry_signal.r_r_ratio,
                "lot_size": entry_signal.lot_size,
                "confidence": entry_signal.confidence,
                "confluence_score": top_score.total_score,
                "weighted_score": top_score.weighted_score,
                "reason": entry_signal.reason
            }
        
        # Prepare warnings
        warnings_list = []
        if not scored_strategies:
            # Provide more context about why no strategies were found
            if adx_h1 > 25:
                warnings_list.append(f"ADX {adx_h1:.1f} > 25 - Market trending, range scalps disabled (all strategies filtered)")
            elif risk_checks.get("3_confluence_passed") == False:
                warnings_list.append(f"No strategies found - Entry conditions not met (confluence score: {risk_checks.get('confluence_score', 0)}/100)")
            elif risk_checks.get("range_valid") == False:
                warnings_list.append("No strategies found - Range invalidated or breaking down")
            else:
                warnings_list.append("No strategies found - Entry conditions not met by any strategy (check indicators, price position, order flow)")
        elif adx_h1 > 25:
            warnings_list.append(f"ADX {adx_h1:.1f} > 25 - Market trending, range scalps disabled")
        
        # Combine all warnings (data quality + strategy warnings)
        all_warnings = data_quality_warnings + warnings_list
        
        # Prepare early exit triggers
        early_exit_triggers = [
            "Range invalidation (2+ candles outside range)",
            "M15 BOS confirmed",
            "Quick move to +0.5R (move SL to breakeven)",
            "Stagnation after 1 hour",
            "Opposite order flow shift"
        ]
        
        # Build response
        response = {
            "range_detected": True,
            "range_structure": range_data.to_dict(),
            "risk_checks": risk_checks,
            "top_strategy": top_strategy,
            "early_exit_triggers": early_exit_triggers,
            "session_context": f"{session_info.get('name', 'Unknown')} session",
            "warnings": all_warnings if all_warnings else []
        }
        
        logger.info(f"✅ Range scalping analysis complete for {symbol_normalized}")
        
        return response
        
    except Exception as e:
        logger.error(f"❌ Range scalping analysis failed: {e}", exc_info=True)
        return {
            "range_detected": False,
            "error": f"Analysis failed: {str(e)}",
            "warnings": [f"Error during analysis: {str(e)}"]
        }

