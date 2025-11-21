# 🤖 Auto Execution System - ChatGPT Instructions

## 🎯 **System Overview**

The Auto Execution System allows ChatGPT to create trade plans that are monitored and executed automatically when specific conditions are met. This solves the problem of waiting for conditions like CHOCH Bear or rejection wicks that may or may not occur.

---

## 🔧 **How It Works**

### **1. ChatGPT Creates Trade Plan:**
- User requests a trade plan with specific conditions
- ChatGPT creates a plan using the auto execution system
- Plan is stored in database with conditions to monitor

### **2. System Monitors Conditions:**
- Background system continuously monitors market conditions
- Checks for CHOCH Bear/Bull, rejection wicks, price breakouts, etc.
- Monitors every 30 seconds for pending plans

### **3. Automatic Execution:**
- When conditions are met, system executes trade automatically
- Sends Telegram notification about executed trade
- Updates plan status in database

---

## 🛠️ **Available Tools**

### **1. Create CHOCH Plan:**
```
tool_create_choch_plan(
    symbol: "BTCUSD",
    direction: "SELL",
    entry_price: 113750.0,
    stop_loss: 113950.0,
    take_profit: 113250.0,
    volume: 0.01,
    choch_type: "bear",  # "bear" or "bull"
    price_tolerance: None,  # Auto-calculated: BTCUSD=100.0, XAUUSD=5.0, Forex=0.001
    expires_hours: 24,
    notes: "M5 CHOCH Bear detection plan"
)
```

### **2. Create Rejection Wick Plan:**
```
tool_create_rejection_wick_plan(
    symbol: "BTCUSD",
    direction: "SELL",
    entry_price: 113750.0,
    stop_loss: 113950.0,
    take_profit: 113250.0,
    volume: 0.01,
    price_tolerance: None,  # Auto-calculated: BTCUSD=100.0, XAUUSD=5.0, Forex=0.001
    expires_hours: 24,
    notes: "Rejection wick detection plan"
)
```

### **3. Create General Plan:**
```
tool_create_auto_trade_plan(
    symbol: "BTCUSD",
    direction: "SELL",
    entry_price: 113750.0,
    stop_loss: 113950.0,
    take_profit: 113250.0,
    volume: 0.01,
    conditions: {
        "choch_bear": True,
        "price_near": 113750.0,
        "tolerance": None  # Auto-calculated based on symbol (BTCUSD=100.0, XAUUSD=5.0, Forex=0.001)
    },
    expires_hours: 24,
    notes: "Custom conditions plan"
)
```

### **4. Create Range Scalping Plan:**
```
tool_create_range_scalp_plan(
    symbol: "BTCUSDc",
    direction: "BUY",
    entry_price: 105350.0,
    stop_loss: 105100.0,
    take_profit: 106100.0,
    volume: 0.01,
    min_confluence: 80,  # Minimum confluence score (default: 80)
    price_tolerance: 100.0,  # Auto-calculated if not provided
    expires_hours: 8,  # Default 8 hours for range scalping
    notes: "Range scalping BUY at lower boundary"
)
```

**🎯 When to Use Range Scalping Plan:**
- User asks: "set alert for range scalping and make it auto-execute"
- User asks: "create auto-execution for range scalp"
- User wants to wait for confluence >= 80 and structure confirmation before executing
- Range-bound market conditions detected

**📊 What It Monitors:**
1. **Range Scalping Confluence Score** - Must reach >= min_confluence (default: 80)
   - Structure (40pts) - Requires 3+ range touches
   - Location (35pts) - Price at edge (<0.5 ATR from boundary)
   - Confirmation (25pts) - RSI extreme OR rejection wick OR tape pressure
2. **Structure Confirmation** - CHOCH/BOS on M15 matching trade direction
3. **Price Near Entry** - Price within tolerance of entry zone

**⚡ Auto-Execution Flow:**
- System checks every 30 seconds
- When confluence >= 80 AND structure confirmed AND price near entry → Trade executes automatically
- Discord notification sent on execution

### **5. Cancel Plan:**
```
tool_cancel_auto_plan(plan_id: "chatgpt_abc123")
```

### **6. Get Plan Status:**
```
tool_get_auto_plan_status(plan_id: "chatgpt_abc123")
```

### **7. Get System Status:**
```
tool_get_auto_system_status()
```

---

## 📋 **ChatGPT Workflow**

### **When User Requests Auto-Execution Plan:**

#### **Step 1: Create Plan**
```
User: "Create a CHOCH Bear plan for BTCUSD at 113,750"
ChatGPT: Uses tool_create_choch_plan() to create the plan
```

#### **Step 2: Confirm Plan**
```
ChatGPT: "✅ Auto-executing trade plan created successfully!

📊 Plan ID: chatgpt_abc123
💱 Symbol: BTCUSD
📈 Direction: SELL
💰 Entry: 113,750
🛡️ SL: 113,950
🎯 TP: 113,250
📦 Volume: 0.01 lots
⏰ Expires: 24 hours
🔍 Conditions: CHOCH Bear detection near 113,750

🤖 System will monitor M5 structure and execute automatically when CHOCH Bear is confirmed. You'll receive a Telegram notification when the trade is executed."
```

#### **Step 3: Monitor Status**
```
User: "Check my auto plans"
ChatGPT: Uses tool_get_auto_plan_status() to show all pending plans
```

---

## 🎯 **Example Scenarios**

### **Scenario 1: CHOCH Bear Plan**
```
User: "Create a CHOCH Bear plan for BTCUSD at 113,750"

ChatGPT Response:
✅ Auto-executing CHOCH Bear plan created!

📊 Plan ID: chatgpt_abc123
💱 Symbol: BTCUSD
📈 Direction: SELL
💰 Entry: 113,750
🛡️ SL: 113,950 (200 points)
🎯 TP: 113,250 (500 points)
📦 Volume: 0.01 lots
⏰ Expires: 24 hours
🔍 Conditions: CHOCH Bear detection near 113,750

🤖 System will monitor M5 structure and execute automatically when CHOCH Bear is confirmed. You'll receive a Telegram notification when the trade is executed.
```

### **Scenario 2: Rejection Wick Plan**
```
User: "Create a rejection wick plan for XAUUSD at 2,650"

ChatGPT Response:
✅ Auto-executing rejection wick plan created!

📊 Plan ID: chatgpt_def456
💱 Symbol: XAUUSD
📈 Direction: BUY
💰 Entry: 2,650
🛡️ SL: 2,630 (20 points)
🎯 TP: 2,690 (40 points)
📦 Volume: 0.01 lots
⏰ Expires: 24 hours
🔍 Conditions: Rejection wick detection near 2,650

🤖 System will monitor for rejection wick patterns and execute automatically when detected. You'll receive a Telegram notification when the trade is executed.
```

### **Scenario 3: Range Scalping Auto-Execution**
```
User: "Set an alert for range scalping and make it automatically execute once confluence reaches 80"

ChatGPT Response:
✅ Range Scalping Auto-Execution Plan Created!

📊 Plan ID: chatgpt_xyz789
💱 Symbol: BTCUSDc
📈 Direction: BUY
💰 Entry: 105,350
🛡️ SL: 105,100 (250 points)
🎯 TP: 106,100 (750 points)
📦 Volume: 0.01 lots
⏰ Expires: 8 hours
🔍 Conditions:
   • Confluence score >= 80 (Structure + Location + Confirmation)
   • M15 CHOCH/BOS bullish confirmation
   • Price within 100 points of entry

🤖 System will monitor range scalping confluence every 30 seconds and execute automatically when:
   ✅ Confluence reaches 80+
   ✅ M15 structure confirms bullish reversal
   ✅ Price approaches entry zone (105,350)

You'll receive a Discord notification when the trade executes.
```

### **Scenario 4: Check Status**
```
User: "Check my auto plans"

ChatGPT Response:
📊 Auto Execution System Status

🎯 Active Plans: 3
⏰ System Status: Running
🔄 Check Interval: 30 seconds

📋 Pending Plans:

1. Plan ID: chatgpt_abc123
   💱 BTCUSD SELL @ 113,750
   🔍 CHOCH Bear detection
   ⏰ Created: 2025-10-15 10:30:00
   ⏰ Expires: 2025-10-16 10:30:00

2. Plan ID: chatgpt_def456
   💱 XAUUSD BUY @ 2,650
   🔍 Rejection wick detection
   ⏰ Created: 2025-10-15 10:35:00
   ⏰ Expires: 2025-10-16 10:35:00

3. Plan ID: chatgpt_xyz789
   💱 BTCUSDc BUY @ 105,350
   🔍 Range scalping (confluence >= 80)
   ⏰ Created: 2025-10-15 11:00:00
   ⏰ Expires: 2025-10-15 19:00:00

🤖 System is monitoring all plans and will execute automatically when conditions are met.
```

---

## 🚀 **Benefits**

### **✅ Solves the Waiting Problem:**
- **No need to wait** for conditions to occur
- **No manual monitoring** required
- **Automatic execution** when conditions are met

### **✅ Professional Risk Management:**
- **Automatic execution** with proper SL/TP
- **Intelligent exits** enabled automatically
- **Telegram notifications** for executed trades

### **✅ Flexible Conditions:**
- **CHOCH Bear/Bull** detection
- **Rejection wick** patterns
- **Price breakouts** above/below levels
- **Range scalping confluence** monitoring (confluence >= 80)
- **Custom conditions** for specific setups

### **✅ System Reliability:**
- **Background monitoring** every 30 seconds
- **Database storage** for plan persistence
- **Automatic expiration** to prevent stale plans
- **Error handling** and logging

---

## 🎉 **Result: Complete Auto-Execution System**

**ChatGPT can now create trade plans that are monitored and executed automatically when conditions are met. No more waiting for CHOCH Bear or rejection wicks - the system handles everything automatically!**
