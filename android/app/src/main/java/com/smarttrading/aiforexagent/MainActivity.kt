package com.smarttrading.aiforexagent

import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.smarttrading.aiforexagent.ui.*

enum class Screen(val label: String, val glyph: String) {
    Dashboard("Home", "◈"), Analysis("Analysis", "◎"), Chart("Chart", "▮"), Signals("Signals", "⚡"), More("More", "☰"),
    Positions("Open Positions", ""), History("Trade History", ""), Analytics("Analytics", ""), Settings("Settings", ""), Status("System Status", "")
}

class MainActivity : ComponentActivity() {
    private val vm: AppViewModel by viewModels()
    private val notifPerm = registerForActivityResult(ActivityResultContracts.RequestPermission()) {}
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        if (Build.VERSION.SDK_INT >= 33) notifPerm.launch(android.Manifest.permission.POST_NOTIFICATIONS)
        setContent { AppTheme { Root(vm) } }
    }
}

@Composable
fun Root(vm: AppViewModel) {
    val ui by vm.ui.collectAsStateWithLifecycle()
    var screen by remember { mutableStateOf(Screen.Dashboard) }
    var approvalId by remember { mutableStateOf<String?>(null) }
    if (!ui.configured) { Surface(Modifier.fillMaxSize()) { SettingsScreen(vm, ui, firstRun = true) }; return }
    BackHandler(enabled = approvalId != null || screen.ordinal > Screen.More.ordinal) {
        if (approvalId != null) { approvalId = null; vm.clearResult() } else screen = Screen.More
    }
    LaunchedEffect(screen) { if (screen in listOf(Screen.History, Screen.Analytics, Screen.Settings, Screen.Dashboard)) vm.loadExtra() }
    Scaffold(
        containerColor = Bg,
        bottomBar = {
            NavigationBar(containerColor = Panel) {
                listOf(Screen.Dashboard, Screen.Analysis, Screen.Chart, Screen.Signals, Screen.More).forEach { s ->
                    NavigationBarItem(
                        selected = screen == s || (s == Screen.More && screen.ordinal > Screen.More.ordinal),
                        onClick = { screen = s; approvalId = null },
                        icon = { Text(s.glyph) }, label = { Text(s.label) })
                }
            }
        }
    ) { pad ->
        Column(Modifier.padding(pad).fillMaxSize().padding(horizontal = 12.dp)) {
            ConnectionBanner(ui)
            val aid = approvalId
            if (aid != null) {
                ApprovalScreen(vm, ui, aid) { approvalId = null; vm.clearResult() }
            } else when (screen) {
                Screen.Dashboard -> DashboardScreen(ui) { approvalId = it }
                Screen.Analysis -> AnalysisScreen(ui)
                Screen.Chart -> ChartScreen(vm, ui)
                Screen.Signals -> SignalsScreen(ui) { approvalId = it }
                Screen.More -> MoreScreen { screen = it }
                Screen.Positions -> PositionsScreen(ui)
                Screen.History -> HistoryScreen(ui)
                Screen.Analytics -> AnalyticsScreen(ui)
                Screen.Settings -> SettingsScreen(vm, ui, firstRun = false)
                Screen.Status -> StatusScreen(ui)
            }
        }
    }
}
