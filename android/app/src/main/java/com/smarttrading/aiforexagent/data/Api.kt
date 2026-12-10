package com.smarttrading.aiforexagent.data

import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import retrofit2.http.*

interface Api {
    @GET("api/v1/health") suspend fun health(): JsonElement
    @POST("api/v1/auth/login") suspend fun login(@Body body: JsonObject): JsonElement
    @GET("api/v1/status") suspend fun status(): JsonElement
    @GET("api/v1/account") suspend fun account(): JsonElement
    @GET("api/v1/overview") suspend fun overview(): JsonElement
    @GET("api/v1/symbols") suspend fun symbols(): JsonElement
    @GET("api/v1/analysis") suspend fun analysis(): JsonElement
    @GET("api/v1/candles/{symbol}/{tf}") suspend fun candles(@Path("symbol") s: String, @Path("tf") tf: String, @Query("count") count: Int = 120): JsonElement
    @GET("api/v1/signals") suspend fun signals(@Query("limit") limit: Int = 100): JsonElement
    @POST("api/v1/signals/{id}/approve") suspend fun approve(@Path("id") id: String, @Header("Idempotency-Key") key: String): JsonElement
    @POST("api/v1/signals/{id}/reject") suspend fun reject(@Path("id") id: String, @Body body: JsonObject): JsonElement
    @GET("api/v1/positions") suspend fun positions(): JsonElement
    @GET("api/v1/history") suspend fun history(@Query("days") days: Int = 30): JsonElement
    @GET("api/v1/analytics") suspend fun analytics(@Query("days") days: Int = 90): JsonElement
    @GET("api/v1/news") suspend fun news(): JsonElement
    @GET("api/v1/settings") suspend fun settings(): JsonElement
    @PUT("api/v1/settings") suspend fun putSettings(@Body body: JsonObject): JsonElement
}
