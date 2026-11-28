package `in`.medilink.patient.ui.navigation

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.LocalHospital
import androidx.compose.material.icons.filled.Security
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.hilt.navigation.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import `in`.medilink.patient.data.prefs.PatientPreferences
import `in`.medilink.patient.ui.auth.LoginScreen
import `in`.medilink.patient.ui.consents.ConsentScreen
import `in`.medilink.patient.ui.i18n.LocalAppStrings
import `in`.medilink.patient.ui.i18n.stringsForLanguage
import `in`.medilink.patient.ui.reports.ReportsScreen
import `in`.medilink.patient.ui.request.ActiveRequestScreen
import `in`.medilink.patient.ui.settings.SettingsScreen

sealed class PatientRoute(val route: String) {
    data object Login : PatientRoute("login")
    data object Request : PatientRoute("request")
    data object Reports : PatientRoute("reports")
    data object Consents : PatientRoute("consents")
    data object Settings : PatientRoute("settings")
}

private data class BottomTab(
    val route: String,
    val label: String,
    val icon: ImageVector,
)

@Composable
fun MediLinkNavRoot(preferences: PatientPreferences) {
    val session by preferences.state.collectAsStateWithLifecycle()
    val strings = stringsForLanguage(session.language)
    val navController = rememberNavController()
    val navBackStackEntry by navController.currentBackStackEntryAsState()
    val currentRoute = navBackStackEntry?.destination?.route
    val linkViewModel: LinkRequestsViewModel = hiltViewModel()
    val linkState by linkViewModel.uiState.collectAsStateWithLifecycle()
    val snackbarHostState = remember { SnackbarHostState() }
    val coroutineScope = rememberCoroutineScope()
    val clipboard = LocalClipboardManager.current

    val startDestination = if (
        session.patientId.isNullOrBlank() ||
        session.patientUid.isNullOrBlank() ||
        session.accessToken.isNullOrBlank()
    ) {
        PatientRoute.Login.route
    } else {
        PatientRoute.Request.route
    }

    LaunchedEffect(currentRoute, session.patientId, session.accessToken) {
        if (
            currentRoute != null &&
            currentRoute != PatientRoute.Login.route &&
            (session.patientId.isNullOrBlank() || session.accessToken.isNullOrBlank())
        ) {
            navController.navigate(PatientRoute.Login.route) {
                popUpTo(0) { inclusive = true }
            }
            return@LaunchedEffect
        }
        if (
            currentRoute != PatientRoute.Login.route &&
            !session.patientId.isNullOrBlank() &&
            !session.accessToken.isNullOrBlank()
        ) {
            while (isActive) {
                linkViewModel.refreshPendingLinks()
                delay(3000L)
            }
        }
    }

    LaunchedEffect(linkState.statusMessage, linkState.errorMessage) {
        val msg = linkState.statusMessage ?: linkState.errorMessage
        if (!msg.isNullOrBlank()) {
            snackbarHostState.showSnackbar(msg)
            linkViewModel.clearMessages()
        }
    }

    val bottomTabs = listOf(
        BottomTab(PatientRoute.Request.route, strings.navRequest, Icons.Filled.LocalHospital),
        BottomTab(PatientRoute.Reports.route, strings.navReports, Icons.Filled.Description),
        BottomTab(PatientRoute.Consents.route, strings.navConsents, Icons.Filled.Security),
        BottomTab(PatientRoute.Settings.route, strings.navSettings, Icons.Filled.Settings),
    )

    CompositionLocalProvider(LocalAppStrings provides strings) {
        Scaffold(
            snackbarHost = { SnackbarHost(snackbarHostState) },
            topBar = {
                if (currentRoute != PatientRoute.Login.route) {
                    Surface(
                        color = MaterialTheme.colorScheme.primaryContainer,
                        tonalElevation = 2.dp,
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .statusBarsPadding()
                                .padding(horizontal = 16.dp, vertical = 10.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = session.patientName ?: "MediLink Patient",
                                    style = MaterialTheme.typography.labelLarge,
                                    color = MaterialTheme.colorScheme.onPrimaryContainer,
                                )
                                Text(
                                    text = "UID: ${session.patientUid ?: "----------"}",
                                    style = MaterialTheme.typography.titleMedium.copy(
                                        fontFamily = FontFamily.Monospace,
                                        fontWeight = FontWeight.Bold,
                                    ),
                                    color = MaterialTheme.colorScheme.primary,
                                )
                            }
                            if (!session.patientUid.isNullOrBlank()) {
                                IconButton(
                                    onClick = {
                                        clipboard.setText(AnnotatedString(session.patientUid!!))
                                        coroutineScope.launch {
                                            snackbarHostState.showSnackbar("10-digit UID copied")
                                        }
                                    },
                                ) {
                                    Icon(
                                        imageVector = Icons.Filled.ContentCopy,
                                        contentDescription = "Copy 10-digit UID",
                                        tint = MaterialTheme.colorScheme.primary,
                                    )
                                }
                            }
                        }
                    }
                }
            },
            bottomBar = {
                if (currentRoute != PatientRoute.Login.route) {
                    NavigationBar {
                        bottomTabs.forEach { tab ->
                            NavigationBarItem(
                                selected = currentRoute == tab.route,
                                onClick = {
                                    navController.navigate(tab.route) {
                                        popUpTo(navController.graph.findStartDestination().id) {
                                            saveState = true
                                        }
                                        launchSingleTop = true
                                        restoreState = true
                                    }
                                },
                                icon = { Icon(tab.icon, contentDescription = tab.label) },
                                label = { Text(tab.label) },
                            )
                        }
                    }
                }
            },
        ) { innerPadding ->
            NavHost(
                navController = navController,
                startDestination = startDestination,
                modifier = Modifier.padding(innerPadding),
            ) {
                composable(PatientRoute.Login.route) {
                    LoginScreen(
                        currentLanguage = session.language,
                        onSignedIn = {
                            navController.navigate(PatientRoute.Request.route) {
                                popUpTo(PatientRoute.Login.route) { inclusive = true }
                            }
                        },
                    )
                }
                composable(PatientRoute.Request.route) {
                    ActiveRequestScreen()
                }
                composable(PatientRoute.Reports.route) {
                    ReportsScreen()
                }
                composable(PatientRoute.Consents.route) {
                    ConsentScreen()
                }
                composable(PatientRoute.Settings.route) {
                    SettingsScreen(
                        onSignedOut = {
                            navController.navigate(PatientRoute.Login.route) {
                                popUpTo(0) { inclusive = true }
                            }
                        },
                    )
                }
            }

            val pendingLink = linkState.pendingLink
            if (pendingLink != null && currentRoute != PatientRoute.Login.route) {
                AlertDialog(
                    onDismissRequest = {},
                    title = { Text("Hospital Link Confirmation") },
                    text = {
                        Text(
                            "${pendingLink.hospitalName} entered your UID " +
                                "(${pendingLink.patientUid}) and requests access to view " +
                                "your existing medical history and add new medical reports."
                        )
                    },
                    confirmButton = {
                        Button(
                            onClick = { linkViewModel.respond(accept = true) },
                            enabled = !linkState.isSubmitting,
                        ) {
                            Text(if (linkState.isSubmitting) "Confirming..." else "Confirm Link")
                        }
                    },
                    dismissButton = {
                        OutlinedButton(
                            onClick = { linkViewModel.respond(accept = false) },
                            enabled = !linkState.isSubmitting,
                        ) {
                            Text("Decline")
                        }
                    },
                )
            }
        }
    }
}
