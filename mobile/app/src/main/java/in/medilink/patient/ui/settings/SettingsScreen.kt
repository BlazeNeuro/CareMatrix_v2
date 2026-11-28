package `in`.medilink.patient.ui.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.hilt.navigation.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import `in`.medilink.patient.data.prefs.AppLanguage
import `in`.medilink.patient.ui.i18n.LocalAppStrings

@Composable
fun SettingsScreen(
    onSignedOut: () -> Unit,
    viewModel: SettingsViewModel = hiltViewModel(),
) {
    val strings = LocalAppStrings.current
    val session by viewModel.sessionState.collectAsStateWithLifecycle()

    var baseUrlInput by remember(session.baseUrl) { mutableStateOf(session.baseUrl) }
    var pollingInput by remember(session.pollingSeconds) {
        mutableStateOf(session.pollingSeconds.toString())
    }
    var savedBanner by remember { mutableStateOf(false) }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Text(text = strings.settingsTitle, style = MaterialTheme.typography.headlineSmall)

        Card(modifier = Modifier.fillMaxWidth()) {
            Column(
                modifier = Modifier.padding(16.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp),
            ) {
                Text(
                    text = session.patientName ?: "MediLink Patient",
                    style = MaterialTheme.typography.titleMedium,
                )
                Text(
                    text = session.phone ?: "",
                    style = MaterialTheme.typography.bodyMedium,
                )
                Text(
                    text = "ID: ${session.patientId ?: "-"}",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }

        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(text = strings.languageLabel, style = MaterialTheme.typography.titleMedium)
            Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                FilterChip(
                    selected = session.language == AppLanguage.ENGLISH,
                    onClick = { viewModel.setLanguage(AppLanguage.ENGLISH) },
                    label = { Text("English") },
                )
                FilterChip(
                    selected = session.language == AppLanguage.HINDI,
                    onClick = { viewModel.setLanguage(AppLanguage.HINDI) },
                    label = { Text("हिन्दी") },
                )
            }
        }

        OutlinedTextField(
            value = baseUrlInput,
            onValueChange = {
                baseUrlInput = it
                savedBanner = false
            },
            label = { Text(strings.apiBaseUrlLabel) },
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )

        OutlinedTextField(
            value = pollingInput,
            onValueChange = {
                pollingInput = it
                savedBanner = false
            },
            label = { Text(strings.pollingIntervalLabel) },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
            singleLine = true,
            modifier = Modifier.fillMaxWidth(),
        )

        Button(
            onClick = {
                viewModel.updateNetworkSettings(baseUrlInput, pollingInput)
                savedBanner = true
            },
            modifier = Modifier
                .fillMaxWidth()
                .height(54.dp),
        ) {
            Text(strings.saveSettingsButton)
        }

        if (savedBanner) {
            Text(
                text = "Saved.",
                color = MaterialTheme.colorScheme.primary,
                style = MaterialTheme.typography.bodyMedium,
            )
        }

        Card(modifier = Modifier.fillMaxWidth()) {
            Text(
                text = strings.dpdpSummary,
                modifier = Modifier.padding(14.dp),
                style = MaterialTheme.typography.bodyMedium,
            )
        }

        OutlinedButton(
            onClick = {
                viewModel.signOut()
                onSignedOut()
            },
            colors = ButtonDefaults.outlinedButtonColors(
                contentColor = MaterialTheme.colorScheme.error,
            ),
            modifier = Modifier
                .fillMaxWidth()
                .height(54.dp),
        ) {
            Text(strings.signOutButton)
        }
    }
}
