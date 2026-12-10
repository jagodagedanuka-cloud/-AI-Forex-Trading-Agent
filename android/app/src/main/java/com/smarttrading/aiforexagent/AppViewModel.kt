package com.smarttrading.aiforexagent

import android.app.Application
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.pm.PackageManager
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.smarttrading.aiforexagent.data.*
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import kotlinx.serialization.json.*
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import java.util.UUID

data class UiState(
    val configured: Boolean = false,
    val backendOk: Boolean = false,
    val wsConnected: Boolean = false,
    val error: String? = null,
    val status: JsonElement? = null,
    val account: JsonElement? = null,
    val overview: JsonElement? = null,
    val analysis: JsonElement? = null,
    val signals: List<JsonElement> = emptyList(),
    val signalsFromCache: Boolean = false,
    val positions: JsonElement? = null,
    val history: JsonElement? = null,
    val analytics: JsonElement? = null,
    val news: JsonElement? = null,
    val settings: JsonElement? = null,
    val candles: JsonElement? = null,
    val chartSymbol: String = "EURUSD",
    val chartTf: String = "M15",
    val busy: Boolean = false,
    val approvalResult: String? = null,
)

class AppViewModel(app: Application) : AndroidViewModel(app) {
    val store = SecureStore(app)
    private val repo = Repository(store)
    private val dao = AppDb.get(app).signals()
    private val _ui = MutableStateFlow(UiState(configured = repo.configured()))
    val ui: StateFlow<UiState> = _ui.asStateFlow()
    private var loop: Job? = null
    private var ws: WebSocket? = null
    private val idemKeys = HashMap<String, String>()   // one key per signal => retries can never double-send
    private var lastNotified = HashSet<String>()

    init { if (repo.configured()) start() }

    fun saveConnection(url: String, key: String) {
        store.baseUrl = url; store.apiKey = key; store.token = ""
        _ui.update { it.copy(configured = repo.configured(), error = null) }
        if (repo.configured()) start()
    }

    fun logout() { loop?.cancel(); ws?.close(1000, null); store.clear(); _ui.value = UiState() }

    private fun start() {
        loop?.cancel()
        loop = viewModelScope.launch {
            connectSocket()
            while (true) { refresh(); delay(5000) }
        }
    }

    private fun connectSocket() {
        ws?.close(1000, null)
        ws = try {
            repo.openSocket(object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) { _ui.update { it.copy(wsConnected = true) } }
                override fun onMessage(webSocket: WebSocket, text: String) {
                    val m = try { Json.parseToJsonElement(text) } catch (_: Exception) { return }
                    if (m["type"].str() == "signal") {
                        val d = m["data"]
                        notify(d["signal_id"].str() ?: return, "${d["direction"].str()} ${d["symbol"].str()}",
                            "Setup ready – tap to review and approve (RR ${fmtNum(d["rr1"].dbl())})")
                    }
                    viewModelScope.launch { refresh() }
                }
                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { _ui.update { it.copy(wsConnected = false) } }
                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) { _ui.update { it.copy(wsConnected = false) } }
            })
        } catch (_: Exception) { null }
    }

    private fun notify(id: String, title: String, text: String) {
        if (!store.notifications || !lastNotified.add(id)) return
        val c = getApplication<Application>()
        if (Build.VERSION.SDK_INT >= 33 &&
            ContextCompat.checkSelfPermission(c, android.Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) return
        val nm = c.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(NotificationChannel("signals", "Trade signals", NotificationManager.IMPORTANCE_HIGH))
        nm.notify(id.hashCode(), NotificationCompat.Builder(c, "signals").setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle(title).setContentText(text).setAutoCancel(true).build())
    }

    suspend fun refresh() {
        val s = _ui.value
        var err: String? = null
        suspend fun <T> tryCall(block: suspend Api.() -> T): T? =
            try { repo.call(block) } catch (e: ApiException) { err = e.message; null }
        val health = tryCall { health() }
        if (health == null) {
            val cached = dao.all().map { Json.parseToJsonElement(it.payload) }
            _ui.update { it.copy(backendOk = false, error = err, signals = if (it.signals.isEmpty()) cached else it.signals,
                signalsFromCache = it.signals.isEmpty() && cached.isNotEmpty()) }
            return
        }
        val status = tryCall { status() }
        val account = tryCall { account() }
        val overview = tryCall { overview() }
        val analysis = tryCall { analysis() }
        val signals = tryCall { signals() }
        val positions = tryCall { positions() }
        val candles = tryCall { candles(s.chartSymbol, s.chartTf) }
        if (signals != null) dao.upsert(signals.list().map {
            SignalEntity(it["id"].str() ?: "", it["symbol"].str() ?: "", it["direction"].str() ?: "", it["status"].str() ?: "",
                it.toString(), System.currentTimeMillis()) })
        _ui.update { it.copy(backendOk = true, error = err, status = status ?: it.status, account = account ?: it.account,
            overview = overview ?: it.overview, analysis = analysis ?: it.analysis,
            signals = signals?.list() ?: it.signals, signalsFromCache = false, positions = positions ?: it.positions,
            candles = candles ?: it.candles) }
    }

    fun loadExtra() = viewModelScope.launch {
        val h = try { repo.call { history() } } catch (_: ApiException) { null }
        val a = try { repo.call { analytics() } } catch (_: ApiException) { null }
        val n = try { repo.call { news() } } catch (_: ApiException) { null }
        val st = try { repo.call { settings() } } catch (_: ApiException) { null }
        _ui.update { it.copy(history = h ?: it.history, analytics = a ?: it.analytics, news = n ?: it.news, settings = st ?: it.settings) }
    }

    fun chart(symbol: String, tf: String) {
        _ui.update { it.copy(chartSymbol = symbol, chartTf = tf, candles = null) }
        viewModelScope.launch { refresh() }
    }

    fun approve(id: String) = viewModelScope.launch {
        _ui.update { it.copy(busy = true, approvalResult = null) }
        val key = idemKeys.getOrPut(id) { UUID.randomUUID().toString() }
        val msg = try {
            val r = repo.call { approve(id, key) }
            "${r["status"].str()}: ${r["message"].str() ?: ""}"
        } catch (e: ApiException) { "NOT EXECUTED – ${e.message}" }
        _ui.update { it.copy(busy = false, approvalResult = msg) }
        refresh()
    }

    fun reject(id: String) = viewModelScope.launch {
        _ui.update { it.copy(busy = true) }
        val msg = try { repo.call { reject(id, buildJsonObject { put("reason", "rejected in app") }) }; "REJECTED" }
        catch (e: ApiException) { "Reject failed – ${e.message}" }
        _ui.update { it.copy(busy = false, approvalResult = msg) }
        refresh()
    }

    fun saveSettings(patch: JsonObject) = viewModelScope.launch {
        val msg = try { val r = repo.call { putSettings(patch) }; _ui.update { it.copy(settings = r) }; null }
        catch (e: ApiException) { "Settings rejected – ${e.message}" }
        _ui.update { it.copy(error = msg ?: it.error) }
    }

    fun clearResult() = _ui.update { it.copy(approvalResult = null) }
}
