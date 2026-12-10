package com.smarttrading.aiforexagent.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.smarttrading.aiforexagent.AppViewModel
import com.smarttrading.aiforexagent.Screen
import com.smarttrading.aiforexagent.UiState
import com.smarttrading.aiforexagent.data.*

val SYMBOLS = listOf("XAUUSD", "GBPUSD", "EURUSD", "AUDUSD")
val TFS = listOf("D1", "H4", "H1", "M30", "M15", "M5")

@Composable
fun ConnectionBanner(ui: UiState) {
    if (!ui.backendOk) {
        Surface(color = Down.copy(alpha = 0.2f), modifier = Modifier.fillMaxWidth().padding(top = 8.dp)) {
            Text("Backend unreachable – showing cached data only. No live signals. ${ui.error ?: ""}",
                color = Down, fontSize = 12.sp, modifier = Modifier.padding(8.dp))
        }
    }
}

// ───────────────────────────── SCREEN 1: DASHBOARD
@Composable
fun DashboardScreen(ui: UiState, openSignal: (String) -> Unit) {
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        val acct = ui.account
        Section("Account") {
            KV("Balance", fmtMoney(acct["balance"].dbl()) + " " + (acct["currency"].str() ?: ""))
            KV("Equity", fmtMoney(acct["equity"].dbl()))
            KV("Session (UTC)", acct["session"].str() ?: "–")
            KV("Account type", (acct["mode"].str() ?: "–").uppercase(), if (acct["mode"].str() == "live") Warn else Txt)
            KV("Execution", "MANUAL APPROVAL")
        }
        Section("Connections") {
            val mt5 = ui.status["mt5"]
            StatusDot(ui.backendOk, "Backend ${if (ui.backendOk) "connected" else "DISCONNECTED"}")
            StatusDot(if (!ui.backendOk) null else mt5["ok"].bool(), "MT5 ${if (mt5["ok"].bool() == true) "connected – ${mt5["server"].str() ?: ""}" else "DISCONNECTED"}")
            StatusDot(ui.wsConnected, "Live stream ${if (ui.wsConnected) "on" else "off"}")
        }
        Section("Live market") {
            ui.overview.list().forEach { o ->
                val sym = o["symbol"].str()
                if (o["error"].str() != null) { KV(sym ?: "", "n/a: ${o["error"].str()}", Down); return@forEach }
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(sym ?: "", fontSize = 14.sp)
                    Text("${fmtPrice(o["bid"].dbl(), sym)} / ${fmtPrice(o["ask"].dbl(), sym)}", fontSize = 13.sp)
                    val ch = o["change_pct"].dbl()
                    Text(if (ch == null) "–" else "${fmtNum(ch)}%", color = if ((ch ?: 0.0) >= 0) Up else Down, fontSize = 13.sp)
                    Pill(o["status"].str() ?: "WAIT", statusColor(o["status"].str()))
                }
            }
        }
        val active = ui.signals.filter { it["status"].str() == "PENDING" }
        Section("Active trading signals") {
            if (active.isEmpty()) Text("No confirmed setup. The agent only signals when every condition is met.", color = Dim, fontSize = 13.sp)
            active.forEach { s ->
                val p = s["payload"]
                Row(Modifier.fillMaxWidth().clickable { openSignal(s["id"].str() ?: "") }, horizontalArrangement = Arrangement.SpaceBetween) {
                    Pill(s["direction"].str() ?: "", statusColor(s["direction"].str()))
                    Text(s["symbol"].str() ?: "")
                    Text("RR ${fmtNum(p["rr1"].dbl())}  ›", color = Gold)
                }
            }
        }
    }
}

// ───────────────────────────── SCREEN 2: MARKET ANALYSIS
@Composable
fun AnalysisScreen(ui: UiState) {
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        SYMBOLS.forEach { sym ->
            val a = ui.analysis[sym]
            val px = ui.overview.list().firstOrNull { it["symbol"].str() == sym }
            Section(sym) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text("${fmtPrice(px["bid"].dbl(), sym)} / ${fmtPrice(px["ask"].dbl(), sym)}", fontSize = 15.sp)
                    Pill(a["status"].str() ?: "WAIT", statusColor(a["status"].str()))
                }
                if (a == null) { Text("Waiting for first analysis…", color = Dim); return@Section }
                KV("Market bias (HTF)", a["htf_bias"].str() ?: "–", biasColor(a["htf_bias"].str()))
                KV("Stage ${a["stage"].str()}", "${a["stage_tf"].str()} · ${a["stage_name"].str()}")
                a["timeframes"].entries().sortedBy { TFS.indexOf(it.first) }.forEach { (tf, v) ->
                    val ev = v["last_event"]
                    val evTxt = if (ev == null || ev is kotlinx.serialization.json.JsonNull) "no break" else
                        "${if (ev["mss"].bool() == true) "MSS" else ev["kind"].str()} ${ev["direction"].str()} (${ev["bars_ago"].str()} bars ago)"
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(tf, fontSize = 12.sp, color = Dim, modifier = Modifier.width(36.dp))
                        Text(v["bias"].str() ?: "", color = biasColor(v["bias"].str()), fontSize = 12.sp, modifier = Modifier.width(76.dp))
                        Text(v["labels"].list().takeLast(4).joinToString(" ") { it.str() ?: "" }, fontSize = 11.sp, color = Dim, modifier = Modifier.width(96.dp))
                        Text(evTxt, fontSize = 11.sp)
                    }
                }
                val sw = a["sweep"]
                KV("Liquidity sweep", if (sw == null || sw is kotlinx.serialization.json.JsonNull) "none" else
                    "${sw["side"].str()} @ ${fmtPrice(sw["level"].dbl(), sym)} ${sw["source"].str() ?: ""} – ${sw["status"].str()}")
                val d = a["displacement"]
                KV("Displacement", if (d == null || d is kotlinx.serialization.json.JsonNull) "waiting" else "${d["direction"].str()} ${fmtNum(d["strength_atr"].dbl())}×ATR")
                val f = a["fvg"]
                KV("FVG", if (f == null || f is kotlinx.serialization.json.JsonNull) "none" else
                    "${f["direction"].str()} ${fmtPrice(f["low"].dbl(), sym)}–${fmtPrice(f["high"].dbl(), sym)} ${f["zone"].str() ?: ""}${if (f["mitigated"].bool() == true) " MITIGATED" else ""}")
                val m = a["structure_confirm"]
                KV("MSS / BOS", if (m == null || m is kotlinx.serialization.json.JsonNull) "not confirmed" else "${m["kind"].str()} ${m["direction"].str()}")
                Text("Liquidity levels", color = Dim, fontSize = 12.sp)
                a["levels"].list().take(6).forEach { l ->
                    KV("${l["side"].str()} · ${l["source"].str()} (${l["scope"].str()})", fmtPrice(l["price"].dbl(), sym))
                }
                a["reasons"].list().forEach { Text("• ${it.str()}", color = Warn, fontSize = 12.sp) }
                a["data_issues"].list().forEach { Text("⚠ ${it.str()}", color = Down, fontSize = 12.sp) }
                val n = a["news"]
                if (n != null && n !is kotlinx.serialization.json.JsonNull) Text("News: ${n["reason"].str()}", fontSize = 12.sp, color = if (n["active"].bool() == true) Dim else Warn)
            }
        }
    }
}

// ───────────────────────────── SCREEN 3: TRADING CHART
@Composable
fun ChartScreen(vm: AppViewModel, ui: UiState) {
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            SYMBOLS.forEach { s -> SelectBtn(s, s == ui.chartSymbol) { vm.chart(s, ui.chartTf) } }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            TFS.forEach { t -> SelectBtn(t, t == ui.chartTf) { vm.chart(ui.chartSymbol, t) } }
        }
        CandleChart(ui.candles, ui.chartSymbol, Modifier.fillMaxWidth().height(420.dp))
        Text("Dashed: liquidity · Shaded: FVG · Solid: entry/SL/TP · Labels: swings & BOS/CHoCH/MSS", color = Dim, fontSize = 11.sp)
    }
}

@Composable
fun SelectBtn(label: String, on: Boolean, click: () -> Unit) {
    if (on) Button(click, contentPadding = PaddingValues(horizontal = 8.dp), modifier = Modifier.height(34.dp)) { Text(label, fontSize = 11.sp) }
    else OutlinedButton(click, contentPadding = PaddingValues(horizontal = 8.dp), modifier = Modifier.height(34.dp)) { Text(label, fontSize = 11.sp) }
}

@Composable
fun CandleChart(data: kotlinx.serialization.json.JsonElement?, symbol: String, modifier: Modifier) {
    val candles = data["candles"].list()
    if (candles.isEmpty()) { Box(modifier, contentAlignment = androidx.compose.ui.Alignment.Center) { Text("Loading candles…", color = Dim) }; return }
    val tm = rememberTextMeasurer()
    Canvas(modifier) {
        val rows = candles.map { c -> c.list().drop(1).map { it.dbl() ?: 0.0 } }     // o,h,l,c
        val setup = data["setup"]?.takeIf { it !is kotlinx.serialization.json.JsonNull }
        val prices = mutableListOf<Double>()
        rows.forEach { prices += it[1]; prices += it[2] }
        listOf("entry", "sl", "tp1").forEach { k -> setup[k].dbl()?.let { prices += it } }
        var hi = prices.max(); var lo = prices.min()
        val pad = (hi - lo) * 0.05; hi += pad; lo -= pad
        val padR = 70f
        val w = size.width - padR
        val step = w / rows.size
        fun y(p: Double) = ((hi - p) / (hi - lo) * size.height).toFloat()
        // FVG zones
        data["fvgs"].list().forEach { f ->
            val i = (f["i"].int() ?: 0).coerceAtLeast(0)
            val bull = f["direction"].str() == "bull"
            val top = y(f["high"].dbl() ?: return@forEach); val bot = y(f["low"].dbl() ?: return@forEach)
            drawRect((if (bull) Up else Down).copy(alpha = 0.22f), Offset(i * step, top), Size(w - i * step, bot - top))
        }
        // liquidity levels
        val dash = PathEffect.dashPathEffect(floatArrayOf(12f, 8f))
        data["levels"].list().forEach { l ->
            val p = l["price"].dbl() ?: return@forEach
            if (p < lo || p > hi) return@forEach
            val c = if (l["side"].str() == "BSL") Down else Up
            drawLine(c.copy(alpha = 0.6f), Offset(0f, y(p)), Offset(w, y(p)), 1.5f, pathEffect = dash)
            drawText(tm, l["source"].str() ?: "", Offset(w + 4, y(p) - 8), TextStyle(color = c, fontSize = 9.sp))
        }
        // candles
        rows.forEachIndexed { i, r ->
            val x = i * step + step / 2
            val col = if (r[3] >= r[0]) Up else Down
            drawLine(col, Offset(x, y(r[1])), Offset(x, y(r[2])), 1.5f)
            val t = y(maxOf(r[0], r[3])); val b = y(minOf(r[0], r[3]))
            drawRect(col, Offset(x - step * 0.3f, t), Size(step * 0.6f, (b - t).coerceAtLeast(1.5f)))
        }
        // structure annotations
        data["swings"].list().takeLast(30).forEach { s ->
            val i = s["i"].int() ?: return@forEach; if (i < 0 || i >= rows.size) return@forEach
            val lab = s["label"].str().orEmpty(); if (lab.isEmpty()) return@forEach
            val high = s["kind"].str() == "H"
            drawText(tm, lab, Offset(i * step - 4, if (high) y(rows[i][1]) - 14 else y(rows[i][2]) + 2), TextStyle(color = Dim, fontSize = 8.sp))
        }
        data["events"].list().takeLast(8).forEach { e ->
            val i = e["i"].int() ?: return@forEach; if (i < 0 || i >= rows.size) return@forEach
            val lvl = e["level"].dbl() ?: return@forEach
            val c = if (e["direction"].str() == "bull") Up else Down
            drawLine(c.copy(alpha = 0.5f), Offset(maxOf(0f, (i - 8) * step), y(lvl)), Offset(i * step, y(lvl)), 1f)
            drawText(tm, e["kind"].str() ?: "", Offset(i * step, y(lvl) - 12), TextStyle(color = c, fontSize = 9.sp))
        }
        // trade levels
        fun line(label: String, p: Double?, c: Color) {
            if (p == null) return
            drawLine(c, Offset(0f, y(p)), Offset(w, y(p)), 2f)
            drawText(tm, label, Offset(w + 4, y(p) - 8), TextStyle(color = c, fontSize = 10.sp))
        }
        line("ENTRY", setup["entry"].dbl(), Gold); line("SL", setup["sl"].dbl(), Down)
        line("TP1", setup["tp1"].dbl(), Up); line("TP2", setup["tp2"].dbl(), Up); line("TP3", setup["tp3"].dbl(), Up)
        drawText(tm, fmtPrice(rows.last()[3], symbol), Offset(w + 4, y(rows.last()[3]) - 8), TextStyle(color = Txt, fontSize = 10.sp))
    }
}

// ───────────────────────────── SCREEN 4: SIGNAL CENTER
@Composable
fun SignalsScreen(ui: UiState, open: (String) -> Unit) {
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (ui.signalsFromCache) Text("Offline: showing cached signals (may be expired).", color = Warn, fontSize = 12.sp)
        Section("Current status per instrument") {
            SYMBOLS.forEach { sym ->
                val a = ui.analysis[sym]
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(sym); Pill(a["status"].str() ?: "WAIT", statusColor(a["status"].str()))
                }
                val why = a["reasons"].list().firstOrNull()?.str() ?: a["data_issues"].list().firstOrNull()?.str()
                if (why != null) Text(why, color = Dim, fontSize = 11.sp)
            }
        }
        Text("SIGNALS", color = Gold, fontSize = 11.sp)
        if (ui.signals.isEmpty()) Text("No signals generated yet.", color = Dim)
        ui.signals.forEach { s ->
            val p = s["payload"]
            Section("${s["symbol"].str()} · ${s["status"].str()}", Modifier.clickable { open(s["id"].str() ?: "") }) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Pill(s["direction"].str() ?: "", statusColor(s["direction"].str())); Text("RR1 ${fmtNum(p["rr1"].dbl())}  Risk ${fmtNum(p["risk_pct"].dbl())}%", fontSize = 12.sp)
                }
                p["explanation"].list().forEach { Text("• ${it.str()}", fontSize = 12.sp, color = Dim) }
            }
        }
    }
}

// ───────────────────────────── SCREEN 5: TRADE APPROVAL
@Composable
fun ApprovalScreen(vm: AppViewModel, ui: UiState, id: String, close: () -> Unit) {
    val s = ui.signals.firstOrNull { it["id"].str() == id }
    val p = s?.get("payload")
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (s == null || p == null) { Text("Signal not found.", color = Down); Button(close) { Text("Back") }; return@Column }
        val sym = s["symbol"].str()
        val pending = s["status"].str() == "PENDING"
        Section("Trade approval") {
            KV("Pair", sym ?: ""); KV("Direction", s["direction"].str() ?: "", statusColor(s["direction"].str()))
            KV("Status", s["status"].str() ?: "")
            KV("Entry (indicative)", fmtPrice(p["entry"].dbl(), sym)); KV("Stop loss", fmtPrice(p["sl"].dbl(), sym), Down)
            KV("TP1", "${fmtPrice(p["tp1"].dbl(), sym)}  (${fmtNum(p["rr1"].dbl())}R)", Up)
            KV("TP2", if (p["tp2"].dbl() == null) "none found" else "${fmtPrice(p["tp2"].dbl(), sym)}  (${fmtNum(p["rr2"].dbl())}R)", Up)
            KV("TP3", if (p["tp3"].dbl() == null) "none found" else "${fmtPrice(p["tp3"].dbl(), sym)}  (${fmtNum(p["rr3"].dbl())}R)", Up)
            KV("Lot size", fmtNum(p["lot"].dbl())); KV("Risk %", fmtNum(p["risk_pct"].dbl()) + "%")
            KV("Risk amount", fmtMoney(p["risk_amount"].dbl())); KV("SL distance", fmtNum(p["sl_pips"].dbl(), 1) + " pips")
            KV("Commission est.", fmtMoney(p["commission_estimate"].dbl())); KV("Expires (UTC)", p["expires_at"].str() ?: "")
        }
        Section("Why") { p["explanation"].list().forEach { Text("• ${it.str()}", fontSize = 12.sp) } }
        Text("On approval the backend re-checks price, spread, margin, SL/TP and recalculates the lot before sending to MT5. " +
            "Lot and fills may differ slightly from the figures above.", color = Dim, fontSize = 11.sp)
        ui.approvalResult?.let { Text(it, color = if (it.startsWith("EXECUTED")) Up else Warn, fontSize = 14.sp) }
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
            Button({ vm.approve(id) }, enabled = pending && !ui.busy, modifier = Modifier.weight(1f),
                colors = ButtonDefaults.buttonColors(containerColor = Up)) { Text("APPROVE TRADE") }
            OutlinedButton({ vm.reject(id) }, enabled = pending && !ui.busy, modifier = Modifier.weight(1f)) { Text("REJECT TRADE", color = Down) }
        }
        TextButton(close) { Text("Back") }
    }
}
