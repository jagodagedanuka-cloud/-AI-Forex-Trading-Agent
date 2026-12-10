package com.smarttrading.aiforexagent.ui

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

val Bg = Color(0xFF0B0F14); val Panel = Color(0xFF141A22); val Panel2 = Color(0xFF1B232E)
val Up = Color(0xFF26A69A); val Down = Color(0xFFEF5350); val Warn = Color(0xFFFFB74D)
val Gold = Color(0xFFD4AF37); val Dim = Color(0xFF8A96A6); val Txt = Color(0xFFE6EAF0)

@Composable
fun AppTheme(content: @Composable () -> Unit) = MaterialTheme(
    colorScheme = darkColorScheme(primary = Gold, onPrimary = Color.Black, background = Bg, surface = Panel,
        onSurface = Txt, onBackground = Txt, secondary = Up, error = Down, surfaceVariant = Panel2, onSurfaceVariant = Dim),
    content = content
)

@Composable
fun Section(title: String, modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) {
    Card(modifier.fillMaxWidth(), shape = RoundedCornerShape(10.dp), colors = CardDefaults.cardColors(containerColor = Panel)) {
        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(title.uppercase(), color = Gold, fontSize = 11.sp, fontWeight = FontWeight.Bold, letterSpacing = 1.2.sp)
            content()
        }
    }
}

@Composable
fun KV(k: String, v: String, color: Color = Txt) = Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
    Text(k, color = Dim, fontSize = 13.sp)
    Text(v, color = color, fontSize = 13.sp, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Medium)
}

@Composable
fun Pill(text: String, color: Color) = Surface(color = color.copy(alpha = 0.18f), shape = RoundedCornerShape(50)) {
    Text(text, color = color, fontSize = 11.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp))
}

@Composable
fun StatusDot(ok: Boolean?, label: String) = Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
    Box(Modifier.size(9.dp).then(Modifier), contentAlignment = Alignment.Center) {
        Surface(color = when (ok) { true -> Up; false -> Down; null -> Warn }, shape = RoundedCornerShape(50), modifier = Modifier.size(9.dp)) {}
    }
    Text(label, fontSize = 12.sp, color = Txt)
}

fun statusColor(s: String?) = when (s) { "BUY" -> Up; "SELL" -> Down; "NO_TRADE" -> Dim; else -> Warn }
fun biasColor(s: String?) = when (s) { "BULLISH" -> Up; "BEARISH" -> Down; else -> Dim }
