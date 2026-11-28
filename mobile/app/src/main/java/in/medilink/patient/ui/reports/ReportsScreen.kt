package `in`.medilink.patient.ui.reports

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.hilt.navigation.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import `in`.medilink.patient.ui.i18n.LocalAppStrings

@Composable
fun ReportsScreen(
    viewModel: ReportsViewModel = hiltViewModel(),
) {
    val strings = LocalAppStrings.current
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    val selected = state.selectedReport

    if (selected != null) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            OutlinedButton(
                onClick = { viewModel.selectReport(null) },
                modifier = Modifier.height(48.dp),
            ) {
                Text(strings.backButton)
            }

            Card(modifier = Modifier.fillMaxWidth()) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    AssistChip(onClick = {}, label = { Text(strings.readOnlyBadge) })
                    Text(
                        text = selected.title,
                        style = MaterialTheme.typography.headlineSmall,
                    )
                    Text(
                        text = "${selected.hospitalName} • ${selected.fhirResourceType}",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.primary,
                    )
                    Text(
                        text = selected.summary,
                        style = MaterialTheme.typography.bodyLarge,
                    )
                    Text(
                        text = "Date: ${selected.reportDate}",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Text(
                        text = "SHA-256: ${selected.sha256Hash}",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
        }
        return
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = strings.reportsTitle,
                    style = MaterialTheme.typography.headlineSmall,
                    modifier = Modifier.weight(1f),
                )
                OutlinedButton(
                    onClick = viewModel::refresh,
                    modifier = Modifier.height(48.dp),
                ) {
                    Text(strings.refreshButton)
                }
            }
        }

        if (state.isOfflineFallback) {
            item {
                Card(
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.tertiaryContainer,
                    ),
                ) {
                    Text(
                        text = strings.offlineBanner,
                        modifier = Modifier.padding(12.dp),
                    )
                }
            }
        }

        if (state.isLoading && state.reports.isEmpty()) {
            item { CircularProgressIndicator() }
        } else if (state.reports.isEmpty()) {
            item {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Text(
                        text = strings.reportsEmpty,
                        modifier = Modifier.padding(16.dp),
                        style = MaterialTheme.typography.bodyLarge,
                    )
                }
            }
        } else {
            items(state.reports, key = { it.id }) { report ->
                Card(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { viewModel.selectReport(report) },
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Text(
                            text = report.title,
                            style = MaterialTheme.typography.titleMedium,
                        )
                        Text(
                            text = "${report.hospitalName} • ${report.fhirResourceType}",
                            style = MaterialTheme.typography.bodyMedium,
                        )
                        Text(
                            text = report.reportDate,
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
        }
    }
}
