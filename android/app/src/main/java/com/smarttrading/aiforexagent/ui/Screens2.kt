package com.smarttrading.aiforexagent.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.smarttrading.aiforexagent.AppViewModel
import com.smarttrading.aiforexagent.Screen
import com.smarttrading.aiforexagent.UiState
import com.smarttrading.aiforexagent.data.*
import kotlinx.serialization.json.*

@Composable
fun MoreScreen(go: (Screen) -> Unit) {
    Column(Modifier.padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        listOf(Screen.Positions, Screen.History, Screen.Analytics, Screen.Settings, Screen.Status).forEach {
            Section(it.label, Modifier.clickable { go(it) }) { Text("Open ›", color = Dim) }
        }
    }
}

// ───────────────────────────── SCREEN 6: OPEN POSITIONS (real MT5 positions)
@Composable
fun PositionsScreen(ui: UiState) {
    val ps = ui.positions.list()
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        val total = ps.sumOf { it["profit"].dbl() ?: 0.0 }
        Section("Floating P/L") { Text(fmtMoney(total), fontSize = 22.sp, color = if (total >= 0) Up else Down) }
        if (ps.isEmpty()) Text("No open positions.", color = Dim)
        ps.forEach { p ->
            val sym = p["symbol"].str()
            Section("${sym} · ${p["direction"].str()} ${fmtNum(p["volume"].dbl())} lot") {
                KV("Open", fmtPrice(p["price_open"].dbl(), sym)); KV("Current", fmtPrice(p["price_current"].dbl(), sym))
                KV("SL", fmtPrice(p["sl"].dbl(), sym), Down); KV("TP", fmtPrice(p["tp"].dbl(), sym), Up)
                val pr = p["profit"].dbl() ?: 0.0
                KV("P/L", fmtMoney(pr), if (pr >= 0) Up else Down); KV("Ticket", p["ticket"].str() ?: "")
            }
        }
    }
}

// ───────────────────────────── SCREEN 7: TRADE HISTORY
@Composable
fun HistoryScreen(ui: UiState) {
    val hs = ui.history.list().reversed()
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("Closed trades opened by this agent (last 30 days, ${(ui.account["mode"].str() ?: "").uppercase()} account)", color = Dim, fontSize = 12.sp)
        if (hs.isEmpty()) Text("No closed trades.", color = Dim)
        hs.forEach { t ->
            val sym = t["symbol"].str(); val pr = t["profit"].dbl() ?: 0.0
            Section("$sym · ${t["direction"].str()}") {
                KV("Closed (UTC)", t["closed_at"].str() ?: ""); KV("Volume", fmtNum(t["volume"].dbl()))
                KV("Entry → Exit", "${fmtPrice(t["entry"].dbl(), sym)} → ${fmtPrice(t["exit"].dbl(), sym)}")
                KV("Result", fmtMoney(pr), if (pr >= 0) Up else Down); KV("R multiple", t["r"].dbl()?.let { fmtNum(it) } ?: "n/a")
            }
        }
    }
}

// ───────────────────────────── SCREEN 8: ANALYTICS
@Composable
fun AnalyticsScreen(ui: UiState) {
    val a = ui.analytics
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (a == null) { Text("Loading…", color = Dim); return@Column }
        Section("Performance (${(a["account_mode"].str() ?: "").uppercase()} account – demo/live are never mixed)") {
            KV("Trades", a["count"].str() ?: "0")
            KV("Win rate", a["win_rate"].dbl()?.let { "${fmtNum(it * 100, 1)}%" } ?: "–")
            KV("Profit factor", a["profit_factor"].dbl()?.let { fmtNum(it) } ?: "–")
            KV("Max drawdown", fmtMoney(a["max_drawdown"].dbl())); KV("Average R", a["avg_r"].dbl()?.let { fmtNum(it) } ?: "–")
            KV("Net profit", fmtMoney(a["net_profit"].dbl()))
        }
        listOf("by_symbol" to "Instrument performance", "by_session" to "Session performance", "daily" to "Daily", "weekly" to "Weekly").forEach { (k, title) ->
            Section(title) {
                val e = a[k].entries()
                if (e.isEmpty()) Text("–", color = Dim)
                e.forEach { (name, v) -> KV(name, "${v["count"].str()} trades · ${fmtMoney(v["net"].dbl())} · ${fmtNum((v["win_rate"].dbl() ?: 0.0) * 100, 0)}%") }
            }
        }
        Text("Statistics describe past trades only; they do not predict future results.", color = Dim, fontSize = 11.sp)
    }
}

// ───────────────────────────── SCREEN 9: SETTINGS
@Composable
fun SettingsScreen(vm: AppViewModel, ui: UiState, firstRun: Boolean) {
    var url by remember { mutableStateOf(vm.store.baseUrl) }
    var key by remember { mutableStateOf("") }
    val st = ui.settings
    var risk by remember(st) { mutableStateOf((st["risk_pct"].dbl() ?: 0.5).toString()) }
    var syms by remember(st) { mutableStateOf(st["symbols"].list().mapNotNull { it.str() }.ifEmpty { SYMBOLS }.toSet()) }
    var tfs by remember(st) { mutableStateOf(st["timeframes"].list().mapNotNull { it.str() }.ifEmpty { TFS }.toSet()) }
    var newsOn by remember(st) { mutableStateOf(st["news_filter_enabled"].bool() ?: true) }
    var newsBefore by remember(st) { mutableStateOf((st["news_block_minutes_before"].int() ?: 30).toString()) }
    var newsAfter by remember(st) { mutableStateOf((st["news_block_minutes_after"].int() ?: 30).toString()) }
    var sess by remember(st) { mutableStateOf(st["sessions_enabled"].list().mapNotNull { it.str() }.toSet()) }
    var restrict by remember(st) { mutableStateOf(st["restrict_to_sessions"].bool() ?: false) }
    var allowLive by remember(st) { mutableStateOf(st["allow_live"].bool() ?: false) }
    var notif by remember { mutableStateOf(vm.store.notifications) }
    Column(Modifier.verticalScroll(rememberScrollState()).padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        if (firstRun) Text("AI Forex Trading Agent", fontSize = 22.sp, color = Gold)
        Section("Broker connection / backend") {
            OutlinedTextField(url, { url = it }, label = { Text("Backend URL (https://…)") }, singleLine = true, modifier = Modifier.fillMaxWidth())
            OutlinedTextField(key, { key = it }, label = { Text(if (vm.store.apiKey.isEmpty()) "API key" else "API key (leave empty to keep current)") },
                singleLine = true, visualTransformation = PasswordVisualTransformation(), modifier = Modifier.fillMaxWidth())
            Button({ vm.saveConnection(url, key.ifEmpty { vm.store.apiKey }) }, enabled = url.startsWith("https://") && (key.isNotEmpty() || vm.store.apiKey.isNotEmpty())) { Text("Save & connect") }
            if (!url.startsWith("https://") && url.isNotEmpty()) Text("Only HTTPS backends are accepted.", color = Down, fontSize = 12.sp)
            Text("MT5 account passwords are never entered here – the MT5 terminal on your VPS holds the IC Markets login.", color = Dim, fontSize = 11.sp)
            ui.error?.let { Text(it, color = Down, fontSize = 12.sp) }
        }
        if (firstRun) return@Column
        Section("Risk") {
            OutlinedTextField(risk, { risk = it }, label = { Text("Risk per trade % of equity (max set by backend)") }, singleLine = true,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal), modifier = Modifier.fillMaxWidth())
        }
        Section("Trading instruments") { SYMBOLS.forEach { s -> CheckRow(s, s in syms) { syms = if (it) syms + s else syms - s } } }
        Section("Timeframes analysed") { TFS.forEach { t -> CheckRow(t, t in tfs) { tfs = if (it) tfs + t else tfs - t } } }
        Section("News filter") {
            CheckRow("Block trading around high-impact news", newsOn) { newsOn = it }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(newsBefore, { newsBefore = it }, label = { Text("min before") }, singleLine = true, modifier = Modifier.weight(1f),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                OutlinedTextField(newsAfter, { newsAfter = it }, label = { Text("min after") }, singleLine = true, modifier = Modifier.weight(1f),
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
            }
            Text("Calendar status: ${ui.news["info"]["status"].str() ?: "unknown"} – if not 'connected', news protection is NOT active.", color = Dim, fontSize = 11.sp)
        }
        Section("Sessions") {
            CheckRow("Only signal in selected sessions", restrict) { restrict = it }
            listOf("ASIA", "LONDON", "NEW_YORK").forEach { s -> CheckRow(s, s in sess) { sess = if (it) sess + s else sess - s } }
        }
        Section("Notifications") { CheckRow("Notify me when a setup is ready", notif) { notif = it } }
        Section("Security") {
            CheckRow("Allow execution on LIVE accounts", allowLive) { allowLive = it }
            Text("Off by default. Every trade still needs your manual approval. Demo and live accounts are shown separately.", color = Dim, fontSize = 11.sp)
            OutlinedButton({ vm.logout() }) { Text("Disconnect & wipe stored credentials", color = Down) }
        }
        Button({
            vm.store.notifications = notif
            vm.saveSettings(buildJsonObject {
                put("risk_pct", risk.toDoubleOrNull() ?: 0.5)
                put("symbols", JsonArray(syms.map { JsonPrimitive(it) })); put("timeframes", JsonArray(tfs.map { JsonPrimitive(it) }))
                put("news_filter_enabled", newsOn)
                put("news_block_minutes_before", newsBefore.toIntOrNull() ?: 30); put("news_block_minutes_after", newsAfter.toIntOrNull() ?: 30)
                put("sessions_enabled", JsonArray(sess.map { JsonPrimitive(it) })); put("restrict_to_sessions", restrict)
                put("allow_live", allowLive)
            })
        }, modifier = Modifier.fillMaxWidth()) { Text("Save settings") }
    }
}

@Composable
fun CheckRow(label: String, on: Boolean, change: (Boolean) -> Unit) = Row(
    Modifier.fillMaxWidth().clickable { change(!on) }, horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
    Text(label, fontSize = 14.sp); Switch(on, change)
}

// ───────────────────────────── SCREEN 10: SYSTEM STATUS
@Composable
fun StatusScreen(ui: UiState) {
    val s = ui.status
    Column(Modifier.verticalScroll(rememberScrollState()).padding(vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Section("Live status") {
            StatusDot(ui.backendOk, "Backend")
            StatusDot(s["mt5"]["ok"].bool(), "MT5 terminal  ${s["mt5"]["server"].str() ?: ""}  (${s["mt5"]["account_mode"].str() ?: "–"})")
            StatusDot(s["data_feed"]["ok"].bool(), "Data feed")
            StatusDot(s["strategy_engine"]["ok"].bool(), "Strategy engine  (last scan ${fmtNum(s["strategy_engine"]["last_scan_age_seconds"].dbl(), 0)}s ago)")
            val cal = s["economic_calendar"]["status"].str()
            StatusDot(if (cal == "connected") true else false, "Economic calendar: ${cal ?: "unknown"}")
            StatusDot(s["database"]["ok"].bool(), "Database")
            StatusDot(ui.wsConnected, "WebSocket (${s["websocket"]["clients"].str() ?: "0"} clients on server)")
        }
        Section("Tick age (seconds)") { s["data_feed"]["tick_age_seconds"].entries().forEach { (k, v) -> KV(k, v.str() ?: "no tick") } }
        s["strategy_engine"]["last_error"].str()?.let { Section("Last engine error") { Text(it, color = Down, fontSize = 12.sp) } }
        s["economic_calendar"]["error"].str()?.let { Section("Calendar error") { Text(it, color = Warn, fontSize = 12.sp) } }
    }
}
