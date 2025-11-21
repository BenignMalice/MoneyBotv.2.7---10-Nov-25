# Auto Execution System - ChatGPT Knowledge Guide

## Overview
The Auto Execution System allows ChatGPT to create conditional trade plans that automatically execute when specific market conditions are met. This system monitors MT5 market data and executes trades without manual intervention.

**🚨 CRITICAL REQUIREMENT: You MUST include appropriate conditions in trade plans that match the strategy type!**

**Common Mistakes:**
- ❌ Creating plans with only `price_near` when strategy requires `order_block`, `choch_bull`, or `price_above`
- ❌ Not matching conditions to the strategy described in reasoning/notes
- ❌ Plans execute prematurely because conditions don't match the intended strategy

**✅ Always match conditions to strategy:**
- Order Block strategies → `{"order_block": true}`
- CHOCH/BOS strategies → `{"choch_bull": true}` or `{"choch_bear": true}` or `{"price_above": entry}`
- Breakout strategies → `{"price_above": entry}` or `{"price_below": entry}`
- Rejection Wick strategies → `{"rejection_wick": true}`

## System Architecture
- **Database**: `data/auto_execution.db` (SQLite)
- **Monitoring**: Runs every 30 seconds via background thread
- **Integration**: Started automatically with `chatgpt_bot.py`
- **Notifications**: Discord webhook notifications on execution
- **Web Interface**: View plans at `http://localhost:8010/auto-execution/view`
- **M1 Microstructure Integration** ⭐ NEW - Enhanced condition validation with M1 microstructure analysis

## M1 Microstructure Enhancement ⭐ NEW

### Overview

M1 microstructure analysis enhances all auto-execution plans with:
- **3-candle CHOCH/BOS confirmation** - Reduces false triggers by 50%+
- **Dynamic threshold adaptation** - Adjusts confluence requirements based on symbol, session, and ATR ratio (sensitivity reduced by 10% for smoother adjustments)
- **Session-aware parameters** - Adapts to market volatility by session
- **Asset personality validation** - Symbol-specific behavior patterns
- **Real-time signal learning** - System learns from trade outcomes

**Recent Updates (November 2025):**
- M1 confidence threshold: **60%** (reduced from 70% for more permissive execution)
- Dynamic threshold sensitivity: **Reduced by 10%** (vol_weight and sess_weight values reduced)

### CHOCH Plans

M1 microstructure enhances CHOCH plan triggering:

- **3-candle confirmation** reduces false triggers by 50%+
- **CHOCH + BOS combo** requirement for high-confidence signals
- **Confidence weighting** (threshold: 60%) prevents premature execution
- **Dynamic threshold** adapts to market conditions (symbol, session, ATR ratio)
- **Expected improvement:** 50%+ reduction in false CHOCH triggers

### Rejection Wick Plans

M1 microstructure validates rejection wicks:

- **Authenticity validation** filters out fake dojis
- **Wick ratio analysis** confirms genuine rejection signals
- **Order block confirmation** enhances entry precision
- **Expected improvement:** Elimination of fake engulfing triggers

### Order Block Plans ⭐ NEW

M1 microstructure provides comprehensive order block detection and validation:

- **10-parameter validation checklist** ensures only high-quality institutional OBs trigger execution
- **M1-M5 cross-timeframe validation** confirms HTF alignment
- **Anchor candle identification** confirms correct OB origin
- **Displacement/structure shift** (mandatory) ensures genuine institutional activity
- **FVG detection** confirms imbalance after displacement
- **Volume spike confirmation** validates institutional participation
- **Liquidity grab detection** enhances OB reliability
- **Session context validation** prioritizes OBs during high-volatility sessions
- **Freshness check** prevents duplicate alerts for same OB
- **VWAP + liquidity confluence** confirms zone quality
- **Expected improvement:** 70%+ reduction in false OB triggers, precise entry zones

### Range Scalp Plans

M1 microstructure improves range scalping:

- **Order blocks** provide precise entry zones
- **FVGs** enhance entry confirmation
- **Liquidity zones** improve stop-loss placement (1.5-2 ATR sharper)
- **Dynamic threshold** adapts confluence requirements
- **Expected improvement:** 25% improvement in scalp accuracy

### General Auto-Execution

M1 microstructure improves all auto-execution plans:

- **Structure validation** confirms setup quality
- **Volatility state** prevents entry during dead zones
- **Momentum quality** filters out choppy conditions
- **Trend alignment** confirms higher timeframe bias
- **Session context** adapts aggressiveness to market hours
- **Asset personality** validates symbol-specific behavior
- **Dynamic thresholds** prevent over-triggering in choppy markets

## Available Tools

### 1. `moneybot.create_auto_trade_plan`
Creates a general conditional trade plan.

**Parameters:**
- `symbol` (string): Trading symbol (e.g., "BTCUSD", "EURUSD")
- `direction` (string): "BUY" or "SELL"
- `entry` (number): Entry price
- `stop_loss` (number): Stop loss price
- `take_profit` (number): Take profit price
- `volume` (number, optional): Position size (default: 0.01)
- `conditions` (object, **REQUIRED**): Market conditions to monitor (see Condition Types below)
- `expires_hours` (number, optional): Plan expiry in hours (default: 24)
- `reasoning` (string, optional): Plan description

**🚨 CRITICAL: You MUST include appropriate conditions based on the strategy type!**

**Condition Mapping by Strategy Type:**
- **Order Block strategies** (OB Reversal, OB Continuation, OB Trap, Order Block Rejection) → MUST include `"order_block": true`
- **CHOCH/BOS strategies** (Breakout, Structure Break, Trend Continuation) → MUST include `"choch_bull"` or `"choch_bear"` or `"price_above"`/`"price_below"`
- **Rejection Wick strategies** (Wick Rejection, Pin Bar, Reversal) → MUST include `"rejection_wick": true`
- **Breakout strategies** (Inside Bar Breakout, Volatility Trap, Range Breakout) → MUST include `"price_above"` or `"price_below"`
- **Combined strategies** → Include ALL relevant conditions (e.g., `{"order_block": true, "choch_bull": true}`)

**⚠️ If you don't include proper conditions, the plan will only execute when price reaches entry (price_near), which may not match the intended strategy!**

**Alternative Parameters (Auto-Converted):**
- `trigger_type` (string, optional): Type of trigger - "structure", "rejection_wick", or "price"
- `trigger_value` (string, optional): Specific trigger value:
  - For `trigger_type: "structure"`: `"CHOCH_BULL"`, `"CHOCH_BEAR"`, `"BOS_BULL"`, `"BOS_BEAR"`
  - For `trigger_type: "rejection_wick"`: Any value (sets rejection_wick: true)
  - For `trigger_type: "price"`: `"ABOVE"`, `"BELOW"`, or any value (defaults to price_near)
- `timeframe` (string, optional): Timeframe for structure conditions (default: "M5")

**Note**: If both `conditions` and `trigger_type`/`trigger_value` are provided, `conditions` takes precedence.

### 2. `moneybot.create_choch_plan`
Creates a CHOCH (Change of Character) based trade plan.

**Parameters:**
- `symbol` (string): Trading symbol
- `direction` (string): "BUY" or "SELL"
- `entry` (number): Entry price
- `stop_loss` (number): Stop loss price
- `take_profit` (number): Take profit price
- `volume` (number, optional): Position size (default: 0.01)
- `choch_type` (string, optional): "bear" or "bull" (default: "bear")
- `price_tolerance` (number, optional): Price tolerance - **Auto-calculated if not provided**: BTCUSD=100.0, ETHUSD=10.0, XAUUSD=5.0, Forex=0.001
- `expires_hours` (number, optional): Plan expiry in hours (default: 24)
- `reasoning` (string, optional): Plan description

### 3. `moneybot.create_rejection_wick_plan`
Creates a rejection wick based trade plan.

**Parameters:**
- `symbol` (string): Trading symbol
- `direction` (string): "BUY" or "SELL"
- `entry` (number): Entry price
- `stop_loss` (number): Stop loss price
- `take_profit` (number): Take profit price
- `volume` (number, optional): Position size (default: 0.01)
- `price_tolerance` (number, optional): Price tolerance - **Auto-calculated if not provided**: BTCUSD=100.0, ETHUSD=10.0, XAUUSD=5.0, Forex=0.001
- `expires_hours` (number, optional): Plan expiry in hours (default: 24)
- `reasoning` (string, optional): Plan description

### 4. `moneybot.create_order_block_plan` ⭐ NEW
Creates an order block-based trade plan with comprehensive 10-parameter validation.

### 5. `moneybot.create_bracket_trade_plan` ⭐ NEW
Creates a bracket trade plan (OCO - One Cancels Other) for auto execution.

**Parameters:**
- `symbol` (string): Trading symbol
- `buy_entry` (number): Entry price for BUY order
- `buy_sl` (number): Stop loss for BUY order
- `buy_tp` (number): Take profit for BUY order
- `sell_entry` (number): Entry price for SELL order
- `sell_sl` (number): Stop loss for SELL order
- `sell_tp` (number): Take profit for SELL order
- `volume` (number, optional): Position size for both orders (default: 0.01)
- `conditions` (object, optional): Market conditions to monitor (applied to both plans)
- `expires_hours` (number, optional): Plan expiry in hours (default: 24)
- `reasoning` (string, optional): Plan description

**How It Works:**
- Creates two separate trade plans (BUY and SELL) with shared `bracket_trade_id`
- Both plans monitor conditions independently
- When one side executes, the other is automatically cancelled
- Supports all condition types (order_block, choch, price_above/below, etc.)

**Use Cases:**
- Range breakouts (one side will trigger on breakout)
- Consolidation patterns
- News events (uncertain direction)
- Volatility expansion setups

**Example:**
```json
{
  "symbol": "BTCUSDc",
  "buy_entry": 92000.0,
  "buy_sl": 91000.0,
  "buy_tp": 93000.0,
  "sell_entry": 90000.0,
  "sell_sl": 91000.0,
  "sell_tp": 89000.0,
  "volume": 0.01,
  "conditions": {
    "order_block": true,
    "order_block_type": "auto"
  },
  "expires_hours": 24,
  "reasoning": "Bracket trade for range breakout with order block validation"
}
```

**Note:** This replaces the immediate execution `moneybot.executeBracketTrade` for conditional execution scenarios. Use this when you want to wait for conditions before executing either side.

### 6. `moneybot.create_order_block_plan` ⭐ NEW
Creates an order block-based trade plan with comprehensive 10-parameter validation.

**Parameters:**
- `symbol` (string): Trading symbol
- `direction` (string): "BUY" or "SELL"
- `entry` (number): Entry price (typically near expected OB zone)
- `stop_loss` (number): Stop loss price
- `take_profit` (number): Take profit price
- `volume` (number, optional): Position size (default: 0.01)
- `order_block_type` (string, optional): "bull" (bullish OB only), "bear" (bearish OB only), or "auto" (auto-detect based on plan direction). Default: "auto"
- `min_validation_score` (integer, optional): Minimum validation score (0-100). Default: 60. Only OBs with score >= this threshold will trigger execution.
- `price_tolerance` (number, optional): Price tolerance - **Auto-calculated if not provided**: BTCUSD=100.0, ETHUSD=10.0, XAUUSD=5.0, Forex=0.001
- `expires_hours` (number, optional): Plan expiry in hours (default: 24)
- `reasoning` (string, optional): Plan description

**10-Parameter Validation Checklist:**
The system validates order blocks using a comprehensive checklist:
1. **Anchor Candle Identification** - Confirms the correct candle (last down/up candle before displacement)
2. **Displacement/Structure Shift (Mandatory)** - Requires clear BOS/CHOCH after OB candle
3. **Imbalance/FVG Presence** - Checks for clear Fair Value Gap after displacement
4. **Volume Spike** - Volume on displacement > 1.2x recent average
5. **Liquidity Grab** - Optional but strong: sweep of swing high/low, stop run
6. **Session Context** - OBs strongest during London/NY Open or major news volatility
7. **Higher-Timeframe Alignment** - Checks if OB aligns with M5 trend and M5 BOS/CHOCH
8. **Structural Context** - Avoids OBs in wide consolidations/choppy ranges
9. **Order Block Freshness** - Fresh OBs are higher quality (price hasn't returned to zone)
10. **VWAP + Liquidity Confluence** - Checks if OB zone is near VWAP or significant liquidity zones

**Execution Flow:**
1. System monitors every 30 seconds
2. Fetches M1 data (200 candles) and analyzes microstructure
3. Detects order blocks matching the specified direction
4. Validates each OB using the 10-parameter checklist
5. Checks if validation score >= min_validation_score
6. Verifies entry price is near OB zone (if price_near condition exists)
7. When all conditions met → Trade executes automatically
8. Discord notification sent on execution

### 4. `moneybot.create_range_scalp_plan`
Creates a range scalping auto-execution plan that monitors confluence score and structure confirmation.

**Parameters:**
- `symbol` (string): Trading symbol (e.g., "BTCUSDc", "XAUUSDc")
- `direction` (string): "BUY" or "SELL"
- `entry` (number): Entry price for the range scalp
- `stop_loss` (number): Stop loss price
- `take_profit` (number): Take profit price
- `volume` (number, optional): Position size (default: 0.01)
- `min_confluence` (integer, optional): Minimum confluence score required (default: 80, range: 0-100)
- `price_tolerance` (number, optional): Price tolerance for entry zone (auto-calculated if not provided)
  - BTCUSD: 100.0
  - ETHUSD: 10.0
  - XAUUSD: 5.0
  - Forex: 0.001
- `expires_hours` (number, optional): Plan expiry in hours (default: 8 for range scalping)
- `reasoning` (string, optional): Plan description

**What It Monitors:**
1. **Range Scalping Confluence Score** - Must reach >= min_confluence (default: 80)
   - Calculated using `moneybot.analyse_range_scalp_opportunity` internally
   - Structure (40pts) - Requires 3+ range touches
   - Location (35pts) - Price at edge (<0.5 ATR from boundary)
   - Confirmation (25pts) - RSI extreme OR rejection wick OR tape pressure
2. **Structure Confirmation** - CHOCH/BOS on M15 matching trade direction
   - BUY requires: M15 CHOCH Bull or BOS Bull
   - SELL requires: M15 CHOCH Bear or BOS Bear
3. **Price Near Entry** - Price within tolerance of entry zone

**When to Use:**
- User requests: "set alert for range scalping and make it auto-execute"
- User requests: "create auto-execution for range scalp"
- Range-bound market detected and user wants to wait for high-quality setup
- User wants confluence >= 80 before executing

**Example:**
```json
{
  "symbol": "BTCUSDc",
  "direction": "BUY",
  "entry": 105350.0,
  "stop_loss": 105100.0,
  "take_profit": 106100.0,
  "volume": 0.01,
  "min_confluence": 80,
  "expires_hours": 8,
  "reasoning": "Range scalping BUY at lower boundary - wait for confluence >= 80 and M15 structure confirmation"
}
```

**Execution Flow:**
1. System monitors every 30 seconds
2. Checks if price is within tolerance of entry
3. Runs range scalping analysis to calculate confluence score
4. Checks for M15 structure confirmation (CHOCH/BOS)
5. When all conditions met (confluence >= 80, structure confirmed, price near entry) → Trade executes automatically
6. Discord notification sent on execution

### 6. `moneybot.create_price_breakout_plan`
Creates a price breakout based trade plan.

**Parameters:**
- `symbol` (string): Trading symbol
- `direction` (string): "BUY" or "SELL"
- `entry` (number): Entry price
- `stop_loss` (number): Stop loss price
- `take_profit` (number): Take profit price
- `volume` (number, optional): Position size (default: 0.01)
- `breakout_type` (string, optional): "above" or "below" (default: "above")
- `expires_hours` (number, optional): Plan expiry in hours (default: 24)
- `reasoning` (string, optional): Plan description

### 7. `moneybot.cancel_auto_trade_plan`
Cancels an existing trade plan.

**Parameters:**
- `plan_id` (string): Plan ID to cancel

### 7. `moneybot.get_auto_trade_plan_status`
Gets status of trade plans.

**Parameters:**
- `plan_id` (string, optional): Specific plan ID, or omit for all plans

### 8. `moneybot.get_auto_execution_system_status`
Gets overall system status.

## Condition Types

**⚠️ CRITICAL: Plans MUST have at least one condition to execute automatically. Plans without conditions will be skipped.**

**🚨 MANDATORY: You MUST match conditions to the strategy described in reasoning/notes!**

**Strategy-to-Condition Mapping Guide:**

| Strategy Type | Required Conditions | Example |
|--------------|-------------------|---------|
| **Order Block** (OB Reversal, OB Continuation, OB Trap) | `"order_block": true` + `"order_block_type"` | `{"order_block": true, "order_block_type": "auto"}` |
| **CHOCH/BOS** (Breakout, Structure Break) | `"choch_bull"` or `"choch_bear"` + `"timeframe"` | `{"choch_bull": true, "timeframe": "M5"}` |
| **Rejection Wick** (Wick Rejection, Pin Bar) | `"rejection_wick": true` + `"timeframe"` | `{"rejection_wick": true, "timeframe": "M5"}` |
| **Breakout** (Inside Bar, Volatility Trap, Range Breakout) | `"price_above"` or `"price_below"` | `{"price_above": 91712}` |
| **Combined** (e.g., OB + CHOCH) | Multiple conditions | `{"order_block": true, "choch_bull": true}` |

**Common Mistakes to Avoid:**
- ❌ "OB Reversal" strategy → Only `price_near` condition (WRONG - missing `order_block`)
- ❌ "Inside Bar Breakout" strategy → Only `price_near` condition (WRONG - missing `price_above`/`price_below`)
- ❌ "CHOCH confirmation" in notes → Only `price_near` condition (WRONG - missing `choch_bull`/`choch_bear`)
- ✅ "OB Reversal" strategy → `{"order_block": true, "order_block_type": "auto"}` (CORRECT)
- ✅ "Inside Bar Breakout" strategy → `{"price_above": entry_price}` (CORRECT)
- ✅ "CHOCH confirmation" in notes → `{"choch_bull": true, "timeframe": "M5"}` (CORRECT)

**Note:** Range scalping plans (`moneybot.create_range_scalp_plan`) use special conditions that are automatically set:
- `range_scalp_confluence`: Minimum confluence score (default: 80)
- `structure_confirmation`: Requires CHOCH/BOS on M15
- `price_near`: Entry price with auto-calculated tolerance
- `plan_type`: "range_scalp" (marks plan as range scalping type)

### Price Conditions

#### `price_above` (number)
Execute when current price goes ABOVE this level.
- Use for: Breakout trades, momentum entries
- Example: `"price_above": 108000` → Executes when BTCUSD price breaks above 108,000

#### `price_below` (number)
Execute when current price goes BELOW this level.
- Use for: Breakdown trades, short entries
- Example: `"price_below": 1.0800` → Executes when EURUSD price breaks below 1.0800

#### `price_near` (number)
Execute when price is within tolerance of target price.
- **Optional parameter**: `tolerance` (number) - Maximum distance from target price
  - **IMPORTANT**: If `tolerance` is not provided, the system automatically calculates it based on symbol type:
    - **BTCUSD**: `100.0` (100 dollars)
    - **ETHUSD**: `10.0` (10 dollars)
    - **XAUUSD/GOLD**: `5.0` (5 dollars)
    - **Forex pairs** (EURUSD, GBPUSD, etc.): `0.001` (0.1 pips)
    - **Other cryptocurrencies**: `10.0`
- Use for: Entry at specific price levels, support/resistance entries
- **Recommended tolerance values** (if manually specifying):
  - **Forex pairs** (EURUSD, GBPUSD): `0.0001` to `0.001` (10-100 pips)
  - **Gold** (XAUUSD): `1.0` to `5.0` (1-5 dollars)
  - **Crypto** (BTCUSD): `50.0` to `100.0` (50-100 dollars)
  - **ETHUSD**: `5.0` to `10.0` (5-10 dollars)
- Example: 
  ```json
  {
    "price_near": 108000
  }
  ```
  → For BTCUSD, automatically uses tolerance of 100.0 (price within 100 points of 108,000)
  
  ```json
  {
    "price_near": 108000,
    "tolerance": 50.0
  }
  ```
  → Manually specified tolerance of 50.0 (price within 50 points of 108,000)

### Structure Conditions (Require Timeframe)

#### `choch_bull` (boolean)
Execute when bullish change of character detected (higher highs, higher lows - BOS Bull).
- Detects swing high breaks on specified timeframe
- **Requires**: `timeframe` or `structure_tf` or `tf` parameter
- **Supported timeframes**: M1, M5, M15, M30, H1, H4, D1
- Use for: Trend continuation trades, break of structure entries
- Example:
  ```json
  {
    "choch_bull": true,
    "timeframe": "M15",
    "price_near": 108000,
    "tolerance": 100.0
  }
  ```
  → Executes when M15 BOS Bull is confirmed AND price is near 108,000

#### `choch_bear` (boolean)
Execute when bearish change of character detected (lower highs, lower lows - BOS Bear).
- Detects swing low breaks on specified timeframe
- **Requires**: `timeframe` or `structure_tf` or `tf` parameter
- **Supported timeframes**: M1, M5, M15, M30, H1, H4, D1
- Use for: Trend reversal trades, breakdown entries
- Example:
  ```json
  {
    "choch_bear": true,
    "timeframe": "M15",
    "price_near": 1.0800,
    "tolerance": 0.001
  }
  ```
  → Executes when M15 BOS Bear is confirmed AND price is near 1.0800

#### `rejection_wick` (boolean)
Execute when rejection wick pattern detected (wick-to-body ratio > minimum).
- Analyzes current/last candle for wick rejection
- **Requires**: `timeframe` or `structure_tf` or `tf` parameter (default: M5)
- **Optional**: `min_wick_ratio` (default: 2.0) - Minimum wick-to-body ratio
- Use for: Reversal trades, support/resistance bounces
- Example:
  ```json
  {
    "rejection_wick": true,
    "timeframe": "M5",
    "min_wick_ratio": 2.0,
    "price_near": 4080.0,
    "tolerance": 5.0
  }
  ```
  → Executes when M5 rejection wick detected (wick ratio >= 2.0) AND price is near 4080.0

#### `order_block` (boolean) ⭐ NEW
Execute when institutional order block is detected and validated (M1-M5 validated with 10-parameter checklist).
- **Requires**: M1 microstructure components (automatically available if M1 integration enabled)
- **Optional parameters**:
  - `order_block_type` (string): "bull" (bullish OB only), "bear" (bearish OB only), or "auto" (auto-detect based on plan direction). Default: "auto"
  - `min_validation_score` (integer): Minimum validation score (0-100). Default: 60. Only OBs with score >= this threshold will trigger execution.
  - `timeframe` (string): Always "M1" for order blocks (with M5 cross-timeframe validation)
- **10-Parameter Validation**: Each OB is validated using comprehensive checklist (anchor candle, displacement, FVG, volume, liquidity, session, HTF alignment, structure, freshness, VWAP confluence)
- Use for: High-quality institutional entry zones, precise order block trading
- Example:
  ```json
  {
    "order_block": true,
    "order_block_type": "auto",
    "min_validation_score": 60,
    "price_near": 4080.0,
    "tolerance": 5.0,
    "timeframe": "M1"
  }
  ```
  → Executes when valid order block detected (validation score >= 60) AND entry price is near OB zone

**Note**: You can use `order_block` as a condition in `moneybot.create_auto_trade_plan` OR use the dedicated `moneybot.create_order_block_plan` tool. Both methods work identically - the dedicated tool just sets these conditions automatically.

#### `liquidity_sweep` (boolean) ⭐ NEW
Execute when liquidity sweep (stop hunt) is detected using M1 microstructure analysis.
- **Requires**: M1 analyzer and data fetcher (automatically available if M1 integration enabled)
- Detects when price sweeps through liquidity zones (PDH/PDL, equal highs/lows)
- Use for: Reversal trades after stop hunts, high-probability reversal entries
- Example:
  ```json
  {
    "liquidity_sweep": true,
    "price_near": 4080.0,
    "tolerance": 5.0
  }
  ```
  → Executes when liquidity sweep detected AND price is near 4080.0

#### `vwap_deviation` (boolean) ⭐ NEW
Execute when price deviates from VWAP by a specified threshold.
- **Requires**: M1 analyzer and data fetcher
- **Optional parameters**:
  - `vwap_deviation_threshold` (number): Minimum deviation in standard deviations (default: 2.0σ)
  - `vwap_deviation_direction` (string): "above", "below", or "any" (default: "any")
- Use for: Mean reversion trades, VWAP bounce/fade strategies
- Example:
  ```json
  {
    "vwap_deviation": true,
    "vwap_deviation_threshold": 2.0,
    "vwap_deviation_direction": "above",
    "price_near": 4085.0,
    "tolerance": 5.0
  }
  ```
  → Executes when price is 2.0σ+ above VWAP AND price is near 4085.0

#### `ema_slope` (boolean) ⭐ NEW
Execute when EMA slope aligns with trade direction.
- **Optional parameters**:
  - `ema_period` (integer): EMA period (default: 200 for EMA200)
  - `ema_timeframe` (string): Timeframe for EMA calculation (default: "H1")
  - `ema_slope_direction` (string): "bullish", "bearish", or "any" (default: "any")
  - `min_ema_slope_pct` (number): Minimum slope percentage (default: 0.0)
- Use for: Trend-following trades, momentum continuation
- Example:
  ```json
  {
    "ema_slope": true,
    "ema_period": 200,
    "ema_timeframe": "H1",
    "ema_slope_direction": "bullish",
    "min_ema_slope_pct": 0.1,
    "price_near": 92000.0,
    "tolerance": 100.0
  }
  ```
  → Executes when H1 EMA200 slope is bullish (≥0.1%) AND price is near 92000.0

#### `volatility_state` (string) ⭐ NEW
Execute when volatility state matches specified condition.
- **Requires**: M1 analyzer and data fetcher
- **Values**: "CONTRACTING", "EXPANDING", "STABLE"
- Use for: Volatility-based strategies (breakout on expansion, mean reversion on contraction)
- Example:
  ```json
  {
    "volatility_state": "EXPANDING",
    "price_above": 92000.0
  }
  ```
  → Executes when volatility is EXPANDING AND price breaks above 92000.0

### Combined Conditions ⭐ NEW

You can combine multiple conditions for higher-quality setups:

**Example 1: Liquidity Sweep + Order Block**
```json
{
  "liquidity_sweep": true,
  "order_block": true,
  "order_block_type": "auto",
  "price_near": 4080.0,
  "tolerance": 5.0
}
```
→ Executes when both liquidity sweep AND order block are detected

**Example 2: VWAP Deviation + Rejection Wick**
```json
{
  "vwap_deviation": true,
  "vwap_deviation_threshold": 2.0,
  "vwap_deviation_direction": "above",
  "rejection_wick": true,
  "timeframe": "M5",
  "price_near": 4085.0,
  "tolerance": 5.0
}
```
→ Executes when price is 2.0σ+ above VWAP AND rejection wick forms

**Example 3: EMA Slope + Volatility State**
```json
{
  "ema_slope": true,
  "ema_slope_direction": "bullish",
  "volatility_state": "EXPANDING",
  "price_above": 92000.0
}
```
→ Executes when EMA slope is bullish AND volatility is expanding AND price breaks above 92000.0

### Time Conditions

#### `time_after` (ISO 8601 string)
Execute after specified date/time.
- Format: `"2025-10-31T14:00:00"` or `"2025-10-31T14:00:00+00:00"`
- Use for: Session-based entries (e.g., London session start)
- Example: `"time_after": "2025-10-31T08:00:00"` → Executes after 8 AM on Oct 31

#### `time_before` (ISO 8601 string)
Execute before specified date/time.
- Format: Same as `time_after`
- Use for: End-of-day trades, session exits
- Example: `"time_before": "2025-10-31T17:00:00"` → Must execute before 5 PM

### Volatility Conditions

#### `atr_5m_threshold` (number)
Execute when ATR (Average True Range) on M5 timeframe exceeds this value.
- **Calculation**: Uses last 14 M5 candles to compute ATR
- **Use for**: Ensuring candles are expanding enough for rapid price movement
- **Example**: `"atr_5m_threshold": 4.5` → Executes when ATR(5m) > 4.5 USD
- **Recommended values**:
  - Gold (XAUUSD): 3.0 - 5.0
  - Crypto (BTCUSD): 50 - 200
  - Forex: 0.0005 - 0.002

#### `vix_threshold` (number)
Execute when VIX (Volatility Index) exceeds this value.
- **Source**: Fetched from Yahoo Finance (real-time)
- **Use for**: Confirming broad-market volatility is high enough
- **Example**: `"vix_threshold": 16.5` → Executes when VIX > 16.5
- **Recommended values**:
  - Low volatility: < 15
  - Normal: 15 - 20
  - Elevated: 20 - 30
  - High volatility: > 30

#### `bb_width_threshold` (number)
Execute when Bollinger Bands width (in ATR-equivalent units) exceeds this value.
- **Calculation**: BB Width = (Upper Band - Lower Band) / ATR
- **Use for**: Detecting expansion phase following compression
- **Example**: `"bb_width_threshold": 3.5` → Executes when BB Width > 3.5 ATR-equivalent units
- **Recommended values**: 2.0 - 5.0 (depends on symbol volatility)

#### `volatility_trigger_rule` (number)
Number of volatility conditions that must be met (default: 2).
- **Use with**: `atr_5m_threshold`, `vix_threshold`, `bb_width_threshold`
- **Example**: `"volatility_trigger_rule": 2` → Requires 2 of 3 volatility conditions to be met
- **Typical usage**: `2` for 2-of-3 rule, or `3` for all conditions required

#### Legacy Volatility Conditions

- `min_volatility` (number) - Execute when ATR(5m) is above minimum (legacy)
- `max_volatility` (number) - Execute when ATR(5m) is below maximum (legacy)

**Note**: Prefer using `atr_5m_threshold`, `vix_threshold`, and `bb_width_threshold` with `volatility_trigger_rule` for more flexible volatility monitoring.

### Special Conditions

#### `execute_immediately` (boolean)
Execute immediately without waiting for any other conditions.
- Use for: Manual trigger trades, instant execution
- **Use with caution**: Bypasses all safety checks
- Example: `"execute_immediately": true` → Executes as soon as plan is created

### Timeframe Parameter

When using structure conditions (`choch_bull`, `choch_bear`, `rejection_wick`), specify the timeframe using one of:
- `timeframe` (recommended)
- `structure_tf` 
- `tf`

**Supported timeframes**: `M1`, `M5`, `M15`, `M30`, `H1`, `H4`, `D1` (default: `M5`)

#### How Timeframe Monitoring Works

1. **Timeframe in Conditions**: If you include `"timeframe": "M15"` in the conditions object, the system will:
   - Fetch the last 100 M15 candles from MT5 for structure analysis
   - Check for BOS (Break of Structure) patterns on the M15 timeframe
   - Monitor price proximity on M15 candles

2. **Automatic Extraction from Notes**: If you mention a timeframe in the `notes`/`reasoning` field (e.g., "M15 BOS Bull trigger") but don't include it in conditions:
   - The system automatically extracts it from notes using pattern matching
   - Example: Notes "Trigger trade when BOS Bull confirmed on M15" → Extracts `M15` automatically
   - If no timeframe found, defaults to `M5`

3. **MT5 Candle Fetching**: The system uses MT5's `copy_rates_from_pos()` to fetch historical candles:
   - For structure conditions: Fetches last 100 candles of specified timeframe
   - For rejection wick: Fetches last 3 candles of specified timeframe
   - Candles are checked every 30 seconds during monitoring

**Best Practice**: Always include `"timeframe"` explicitly in conditions for clarity and reliability.

## Example Usage

### Basic Conditional Plan (Price Entry)
```json
{
  "symbol": "BTCUSD",
  "direction": "BUY",
  "entry": 108000,
  "stop_loss": 107400,
  "take_profit": 108950,
  "volume": 0.1,
  "conditions": {
    "price_near": 108000,
    "tolerance": 100.0
  },
  "expires_hours": 24,
  "reasoning": "Scalp buy near liquidity support at 108k"
}
```
**Note**: Tolerance of 100.0 is appropriate for BTCUSD (50-100 range)

### Inside Bar / Volatility Trap / Breakout Plan (CORRECT - with price_above condition)
```json
{
  "symbol": "BTCUSDc",
  "direction": "BUY",
  "entry": 91712,
  "stop_loss": 91502,
  "take_profit": 92261,
  "volume": 0.01,
  "conditions": {
    "price_above": 91712,
    "price_near": 91712,
    "tolerance": 100.0
  },
  "expires_hours": 24,
  "reasoning": "Inside Bar Volatility Trap setup - awaiting breakout confirmation above 91712"
}
```
**✅ CORRECT**: Includes `price_above` condition for breakout strategy

### Order Block Plan (CORRECT - with order_block condition)
```json
{
  "symbol": "XAUUSDc",
  "direction": "SELL",
  "entry": 4063,
  "stop_loss": 4066.2,
  "take_profit": 4055.8,
  "volume": 0.01,
  "conditions": {
    "order_block": true,
    "order_block_type": "bear",
    "min_validation_score": 60,
    "price_near": 4063,
    "tolerance": 5.0,
    "timeframe": "M1"
  },
  "expires_hours": 24,
  "reasoning": "OB Reversal: Countertrend scalp from bearish OB (4063-4065). Wait for M1/M5 bearish engulfing confirmation with CHOCH and RSI rollover below 50."
}
```
**✅ CORRECT**: Includes `order_block: true` condition for OB strategy

### Order Block + CHOCH Combined Plan (CORRECT - with multiple conditions)
```json
{
  "symbol": "XAUUSDc",
  "direction": "BUY",
  "entry": 4060,
  "stop_loss": 4056.5,
  "take_profit": 4068.5,
  "volume": 0.01,
  "conditions": {
    "order_block": true,
    "order_block_type": "auto",
    "min_validation_score": 60,
    "choch_bull": true,
    "timeframe": "M5",
    "price_near": 4060,
    "tolerance": 5.0
  },
  "expires_hours": 24,
  "reasoning": "OB Continuation: Bullish trap reversal from bullish OB (4058-4061). Wait for M5 CHOCH confirmation with volume confirmation before entry."
}
```
**✅ CORRECT**: Includes both `order_block` and `choch_bull` conditions for combined strategy

### CHOCH Plan (Structure-Based)
```json
{
  "symbol": "EURUSD",
  "direction": "BUY",
  "entry": 1.0800,
  "stop_loss": 1.0750,
  "take_profit": 1.0850,
  "volume": 0.01,
  "conditions": {
    "choch_bull": true,
    "timeframe": "M15",
    "price_near": 1.0800,
    "tolerance": 0.001
  },
  "expires_hours": 24,
  "reasoning": "CHOCH bull setup on EURUSD - M15 BOS Bull confirmed"
}
```
**Note**: Using `tool_create_choch_plan` automatically sets these conditions. Alternatively, use `tool_create_auto_trade_plan` with conditions object.

### Rejection Wick Plan (Pattern-Based)
```json
{
  "symbol": "XAUUSD",
  "direction": "SELL",
  "entry": 2000,
  "stop_loss": 2010,
  "take_profit": 1980,
  "volume": 0.01,
  "conditions": {
    "rejection_wick": true,
    "min_wick_ratio": 2.0,
    "timeframe": "M5",
    "price_near": 2000,
    "tolerance": 5.0
  },
  "expires_hours": 24,
  "reasoning": "Rejection wick at 2000 resistance - M5 timeframe"
}
```
**Note**: Tolerance of 5.0 is appropriate for XAUUSD (1-5 range). Using `tool_create_rejection_wick_plan` automatically sets these conditions.

### Bracket Trade Plan (OCO - One Cancels Other) ⭐ NEW

**Method 1: Using dedicated tool** (`moneybot.create_bracket_trade_plan`)
```json
{
  "symbol": "BTCUSDc",
  "buy_entry": 92000.0,
  "buy_sl": 91000.0,
  "buy_tp": 93000.0,
  "sell_entry": 90000.0,
  "sell_sl": 91000.0,
  "sell_tp": 89000.0,
  "volume": 0.01,
  "conditions": {
    "order_block": true,
    "order_block_type": "auto"
  },
  "expires_hours": 24,
  "notes": "Bracket trade for range breakout with order block validation"
}
```

**Method 2: Using general tool** (Not recommended - use dedicated tool instead)
- Bracket trades require two separate plans, so use `moneybot.create_bracket_trade_plan` for automatic OCO handling

**Note**: 
- Creates two separate plans (BUY and SELL) that monitor conditions independently
- When one side executes, the other is automatically cancelled
- Supports all condition types (order_block, choch, price_above/below, liquidity_sweep, etc.)
- Ideal for range breakouts, consolidation patterns, and news events where direction is uncertain

### Order Block Plan (M1-M5 Validated) ⭐ NEW

**Method 1: Using dedicated tool** (`moneybot.create_order_block_plan`)
```json
{
  "symbol": "XAUUSDc",
  "direction": "BUY",
  "entry": 4080.0,
  "stop_loss": 4070.0,
  "take_profit": 4100.0,
  "volume": 0.01,
  "order_block_type": "auto",
  "min_validation_score": 60,
  "expires_hours": 24,
  "reasoning": "Order block BUY plan - wait for bullish OB with validation score >= 60 (M1-M5 validated)"
}
```

**Method 2: Using general tool with conditions** (`moneybot.create_auto_trade_plan`)
```json
{
  "symbol": "XAUUSDc",
  "direction": "BUY",
  "entry": 4080.0,
  "stop_loss": 4070.0,
  "take_profit": 4100.0,
  "volume": 0.01,
  "conditions": {
    "order_block": true,
    "order_block_type": "auto",
    "min_validation_score": 60,
    "price_near": 4080.0,
    "tolerance": 5.0,
    "timeframe": "M1"
  },
  "expires_hours": 24,
  "reasoning": "Order block BUY plan using general tool with order_block condition"
}
```

**Note**: 
- Both methods work identically - `moneybot.create_order_block_plan` is a convenience wrapper that sets the conditions automatically
- `order_block_type: "auto"` automatically matches the plan direction (BUY → bullish OB, SELL → bearish OB)
- `min_validation_score: 60` requires a validation score of at least 60/100 from the 10-parameter checklist
- The system will wait for a valid order block to form and pass all validation checks before executing
- Order blocks are primarily detected on M1 with M5 cross-timeframe validation
- You can combine `order_block` with other conditions (e.g., `choch_bull`, `rejection_wick`) for multi-condition plans

### Immediate Execution Plan
```json
{
  "symbol": "GBPUSD",
  "direction": "BUY",
  "entry": 1.2500,
  "stop_loss": 1.2450,
  "take_profit": 1.2550,
  "conditions": {
    "execute_immediately": true
  },
  "reasoning": "Immediate execution based on current analysis"
}
```

### ❌ WRONG Examples (Missing Required Conditions)

**Example 1: Inside Bar Breakout - Missing price_above condition**
```json
{
  "symbol": "BTCUSDc",
  "direction": "BUY",
  "entry": 91712,
  "conditions": {
    "price_near": 91712,
    "tolerance": 100.0
  },
  "reasoning": "Inside Bar Volatility Trap setup - awaiting breakout confirmation"
}
```
**❌ WRONG**: Missing `price_above` condition - plan will execute when price reaches 91712, not when it breaks above!

**Example 2: Order Block Reversal - Missing order_block condition**
```json
{
  "symbol": "XAUUSDc",
  "direction": "SELL",
  "entry": 4063,
  "conditions": {
    "price_near": 4063,
    "tolerance": 5.0
  },
  "reasoning": "OB Reversal: Countertrend scalp from bearish OB (4063-4065)"
}
```
**❌ WRONG**: Missing `order_block: true` condition - plan will execute when price reaches 4063, not when OB is detected!

**✅ CORRECT VERSIONS:**

**Example 1 (Fixed):**
```json
{
  "symbol": "BTCUSDc",
  "direction": "BUY",
  "entry": 91712,
  "conditions": {
    "price_above": 91712,
    "price_near": 91712,
    "tolerance": 100.0
  },
  "reasoning": "Inside Bar Volatility Trap setup - awaiting breakout confirmation"
}
```

**Example 2 (Fixed):**
```json
{
  "symbol": "XAUUSDc",
  "direction": "SELL",
  "entry": 4063,
  "conditions": {
    "order_block": true,
    "order_block_type": "bear",
    "min_validation_score": 60,
    "price_near": 4063,
    "tolerance": 5.0,
    "timeframe": "M1"
  },
  "reasoning": "OB Reversal: Countertrend scalp from bearish OB (4063-4065)"
}
```

## Important Notes

### Safety Features
- Plans without conditions will NOT execute automatically (safety measure)
- Use `execute_immediately: true` for immediate execution
- All plans have expiry times to prevent indefinite monitoring
- Plans are monitored every 30 seconds

### Symbol Format
- Use standard symbols: "BTCUSD", "EURUSD", "XAUUSD", etc.
- System automatically adds 'c' suffix for MT5 compatibility

### Execution Behavior
- Plans execute as market orders when conditions are met
- Stop loss and take profit are set on the order
- Discord notifications are sent on successful execution
- Failed executions are logged with error details

### Plan Status
- `pending`: Waiting for conditions to be met
- `executed`: Successfully executed
- `cancelled`: Manually cancelled
- `expired`: Expired without execution

## Best Practices

1. **Always specify conditions** - Plans without conditions will be skipped
   - ✅ GOOD: `{"price_near": 108000, "tolerance": 100.0}`
   - ❌ BAD: `{}` (empty conditions)

2. **🚨 CRITICAL: Match conditions to strategy type** - This is the MOST IMPORTANT rule!
   - ✅ GOOD: Reasoning says "OB Reversal" → `{"order_block": true, "order_block_type": "auto", "price_near": entry, "tolerance": X}`
   - ✅ GOOD: Reasoning says "Inside Bar Breakout" → `{"price_above": entry, "price_near": entry, "tolerance": X}`
   - ✅ GOOD: Reasoning says "CHOCH confirmation" → `{"choch_bull": true, "timeframe": "M5", "price_near": entry, "tolerance": X}`
   - ❌ BAD: Reasoning says "OB Reversal" → Only `{"price_near": entry}` (missing order_block condition!)
   - ❌ BAD: Reasoning says "Inside Bar Breakout" → Only `{"price_near": entry}` (missing price_above condition!)
   - ❌ BAD: Reasoning says "CHOCH confirmation" → Only `{"price_near": entry}` (missing choch_bull condition!)

2. **Use appropriate tolerances** - Set realistic price tolerances for your symbols
   - Forex: 0.0001-0.001 (10-100 pips)
   - Gold: 1.0-5.0 (1-5 dollars)
   - BTC: 50-100 (50-100 dollars)
   - ETH: 5-10 (5-10 dollars)

3. **Combine conditions for better entries**
   - Example: `{"choch_bull": true, "timeframe": "M15", "price_near": 108000, "tolerance": 100.0}`
   - Requires BOS Bull confirmation AND price proximity

4. **Set reasonable expiry times** - Don't let plans run indefinitely
   - Default: 24 hours
   - Session-based: 4-8 hours
   - Scalp: 1-4 hours

5. **Monitor plan status** - Check execution status regularly
   - Web dashboard: `http://localhost:8010/auto-execution/view`
   - Use `get_auto_trade_plan_status` tool

6. **Use descriptive reasoning** - Help with plan tracking and debugging

## Common Condition Patterns

### Pattern 1: Simple Price Entry
```json
{
  "conditions": {
    "price_near": 108000,
    "tolerance": 100.0
  }
}
```
Best for: Simple support/resistance entries

### Pattern 2: Breakout Entry
```json
{
  "conditions": {
    "price_above": 108000
  }
}
```
Best for: Momentum breakouts, trend continuation

### Pattern 3: BOS Bull Entry
```json
{
  "conditions": {
    "choch_bull": true,
    "timeframe": "M15",
    "price_near": 108000,
    "tolerance": 100.0
  }
}
```
Best for: Trend confirmation entries after structure break

### Pattern 4: Rejection Wick Entry
```json
{
  "conditions": {
    "rejection_wick": true,
    "min_wick_ratio": 2.0,
    "timeframe": "M5",
    "price_near": 2000.0,
    "tolerance": 5.0
  }
}
```
Best for: Support/resistance bounce entries

### Pattern 5: Time-Based Entry
```json
{
  "conditions": {
    "time_after": "2025-10-31T08:00:00",
    "price_near": 1.0800,
    "tolerance": 0.001
  }
}
```
Best for: Session-based entries (e.g., London open)

### Pattern 6: Combined Structure + Price + Time
```json
{
  "conditions": {
    "choch_bull": true,
    "timeframe": "M15",
    "price_near": 108000,
    "tolerance": 100.0,
    "time_after": "2025-10-31T08:00:00"
  }
}
```
Best for: High-confidence entries requiring multiple confirmations

### Pattern 7: Volatility Threshold Entry (2-of-3 Rule)
```json
{
  "conditions": {
    "price_near": 4007.15,
    "tolerance": 5.0,
    "atr_5m_threshold": 4.5,
    "vix_threshold": 16.5,
    "bb_width_threshold": 3.5,
    "volatility_trigger_rule": 2
  }
}
```
Best for: Scalping strategies requiring volatility confirmation
- Triggers when price is near entry AND at least 2 of 3 volatility conditions are met
- Prevents execution in quiet, low-volatility ranges

### Pattern 8: Range Scalping Auto-Execution (NEW!)
```json
{
  "symbol": "BTCUSDc",
  "direction": "BUY",
  "entry": 105350.0,
  "stop_loss": 105100.0,
  "take_profit": 106100.0,
  "volume": 0.01,
  "min_confluence": 80,
  "expires_hours": 8,
  "reasoning": "Range scalping BUY - wait for confluence >= 80"
}
```
**Use tool:** `moneybot.create_range_scalp_plan` (automatically sets conditions)

Best for: Range-bound markets where you want to wait for high-quality setups
- Monitors confluence score (Structure + Location + Confirmation)
- Requires structure confirmation (CHOCH/BOS on M15)
- Waits for price near entry zone
- Executes automatically when all conditions met (confluence >= 80, structure confirmed, price near entry)

## Error Handling

- Invalid symbols will be rejected
- Missing required parameters will cause 422 errors
- MT5 connection issues will prevent execution
- Discord notification failures are logged but don't stop execution

## Monitoring and Management

- View all plans at: `http://localhost:8010/auto-execution/view`
- Plans are automatically loaded from database on system startup
- Use the web interface to cancel plans manually
- System logs provide detailed execution information

## Integration with Trading System

- Auto execution runs alongside other monitoring systems
- Uses same MT5 connection as main trading system
- Integrates with Discord notification system
- Plans are stored in SQLite database for persistence
