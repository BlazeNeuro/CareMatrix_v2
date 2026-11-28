package `in`.medilink.patient.ui.navigation

import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Description
import androidx.compose.material.icons.filled.LocalHospital
import androidx.compose.material.icons.filled.Security
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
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

    val startDestination = if (session.patientId.isNullOrBlank()) {
        PatientRoute.Login.route
    } else {
        PatientRoute.Request.route
    }

    val bottomTabs = listOf(
        BottomTab(PatientRoute.Request.route, strings.navRequest, Icons.Filled.LocalHospital),
        BottomTab(PatientRoute.Reports.route, strings.navReports, Icons.Filled.Description),
        BottomTab(PatientRoute.Consents.route, strings.navConsents, Icons.Filled.Security),
        BottomTab(PatientRoute.Settings.route, strings.navSettings, Icons.Filled.Settings),
    )

    CompositionLocalProvider(LocalAppStrings provides strings) {
        Scaffold(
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
        }
    }
}
