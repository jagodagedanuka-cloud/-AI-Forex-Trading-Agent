package com.smarttrading.aiforexagent.data

import kotlinx.serialization.json.*
import java.util.Locale

operator fun JsonElement?.get(key: String): JsonElement? = (this as? JsonObject)?.get(key)
fun JsonElement?.str(): String? = if (this is JsonPrimitive && this !is JsonNull) this.content else null
fun JsonElement?.dbl(): Double? = str()?.toDoubleOrNull()
fun JsonElement?.int(): Int? = str()?.toDoubleOrNull()?.toInt()
fun JsonElement?.bool(): Boolean? = str()?.toBooleanStrictOrNull()
fun JsonElement?.list(): List<JsonElement> = (this as? JsonArray)?.toList() ?: emptyList()
fun JsonElement?.entries(): List<Pair<String, JsonElement>> = (this as? JsonObject)?.entries?.map { it.key to it.value } ?: emptyList()

fun digitsFor(symbol: String?) = if (symbol == "XAUUSD") 2 else 5
fun fmtPrice(v: Double?, symbol: String?): String =
    if (v == null) "–" else String.format(Locale.US, "%.${digitsFor(symbol)}f", v)
fun fmtMoney(v: Double?): String = if (v == null) "–" else String.format(Locale.US, "%,.2f", v)
fun fmtNum(v: Double?, d: Int = 2): String = if (v == null) "–" else String.format(Locale.US, "%.${d}f", v)
