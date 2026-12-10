package com.smarttrading.aiforexagent

import com.smarttrading.aiforexagent.data.*
import kotlinx.serialization.json.Json
import org.junit.Assert.*
import org.junit.Test

class JsonHelpersTest {
    private val j = Json.parseToJsonElement("""{"a":{"b":1.5,"s":"x","n":null,"t":true},"l":[1,2],"candles":[["t",1,2,0.5,1.5]]}""")
    @Test fun navigates() { assertEquals(1.5, j["a"]["b"].dbl()!!, 0.0); assertEquals("x", j["a"]["s"].str()) }
    @Test fun nullsAndMissingAreNull() { assertNull(j["a"]["n"].str()); assertNull(j["zzz"]["y"].dbl()); assertNull((null as kotlinx.serialization.json.JsonElement?)["q"]) }
    @Test fun lists() { assertEquals(2, j["l"].list().size); assertTrue(j["a"]["t"].bool()!!) }
    @Test fun formatting() {
        assertEquals("1.10000", fmtPrice(1.1, "EURUSD")); assertEquals("2000.10", fmtPrice(2000.1, "XAUUSD"))
        assertEquals("–", fmtPrice(null, "EURUSD")); assertEquals("1,234.50", fmtMoney(1234.5))
    }
}
