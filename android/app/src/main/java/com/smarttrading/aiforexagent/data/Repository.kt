package com.smarttrading.aiforexagent.data

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import retrofit2.HttpException
import retrofit2.Retrofit
import retrofit2.converter.kotlinx.serialization.asConverterFactory
import java.util.concurrent.TimeUnit

class ApiException(message: String, val code: Int? = null) : Exception(message)

class Repository(private val store: SecureStore) {
    private val json = Json { ignoreUnknownKeys = true; isLenient = true }
    private var api: Api? = null
    private var builtFor: String = ""
    private val http: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(10, TimeUnit.SECONDS).readTimeout(30, TimeUnit.SECONDS)
        .pingInterval(25, TimeUnit.SECONDS)
        .addInterceptor { chain ->
            val b = chain.request().newBuilder()
            if (store.token.isNotEmpty()) b.header("Authorization", "Bearer ${store.token}")
            chain.proceed(b.build())
        }.build()

    fun normalizedUrl(): String {
        var u = store.baseUrl.trim()
        if (u.isNotEmpty() && !u.endsWith("/")) u += "/"
        return u
    }

    fun configured() = normalizedUrl().startsWith("https://") && store.apiKey.isNotEmpty()

    fun api(): Api {
        val u = normalizedUrl()
        if (!u.startsWith("https://")) throw ApiException("Backend URL must start with https://")
        if (api == null || builtFor != u) {
            api = Retrofit.Builder().baseUrl(u).client(http)
                .addConverterFactory(json.asConverterFactory("application/json".toMediaType())).build()
                .create(Api::class.java)
            builtFor = u
        }
        return api!!
    }

    suspend fun login(): Unit = withContext(Dispatchers.IO) {
        try {
            val r = api().login(buildJsonObject { put("api_key", store.apiKey) })
            store.token = r["token"].str() ?: throw ApiException("No token returned")
        } catch (e: HttpException) { throw ApiException(errText(e), e.code()) }
    }

    /** Runs a call; on 401 logs in once and retries. Surfaces the backend's real error message. */
    suspend fun <T> call(block: suspend Api.() -> T): T = withContext(Dispatchers.IO) {
        try {
            if (store.token.isEmpty()) login()
            block(api())
        } catch (e: HttpException) {
            if (e.code() == 401) {
                login()
                try { block(api()) } catch (e2: HttpException) { throw ApiException(errText(e2), e2.code()) }
            } else throw ApiException(errText(e), e.code())
        } catch (e: ApiException) { throw e
        } catch (e: java.io.IOException) { throw ApiException("Cannot reach backend: ${e.message}")
        }
    }

    private fun errText(e: HttpException): String {
        val body = try { e.response()?.errorBody()?.string() } catch (_: Exception) { null }
        val j = try { body?.let { json.parseToJsonElement(it) } } catch (_: Exception) { null }
        return j["message"].str() ?: j["detail"].str() ?: j["error"].str() ?: "HTTP ${e.code()}"
    }

    fun openSocket(listener: WebSocketListener): WebSocket? {
        val u = normalizedUrl()
        if (!u.startsWith("https://")) return null
        val req = Request.Builder().url(u.replaceFirst("https://", "wss://") + "ws").build()
        val ws = http.newWebSocket(req, listener)
        ws.send(buildJsonObject { put("token", store.token) }.toString())
        return ws
    }
}
