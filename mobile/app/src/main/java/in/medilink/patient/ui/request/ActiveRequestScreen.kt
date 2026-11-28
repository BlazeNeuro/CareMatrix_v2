package `in`.medilink.patient.ui.request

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
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import androidx.hilt.navigation.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import `in`.medilink.patient.ui.i18n.LocalAppStrings

@Composable
fun ActiveRequestScreen(
    viewModel: ActiveRequestViewModel = hiltViewModel(),
) {
    val strings = LocalAppStrings.current
    val state by viewModel.uiState.collectAsStateWithLifecycle()

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        item {
            Text(
                text = strings.activeRequestTitle,
                style = MaterialTheme.typography.headlineSmall,
            )
        }

        item {
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                OutlinedTextField(
                    value = state.requestIdInput,
                    onValueChange = viewModel::updateRequestIdInput,
                    label = { Text(strings.requestIdLabel) },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    Button(
                        onClick = { viewModel.trackRequest() },
                        modifier = Modifier
                            .weight(1f)
                            .height(52.dp),
                    ) {
                        Text(strings.loadRequestButton)
                    }
                    OutlinedButton(
                        onClick = viewModel::refreshNow,
                        modifier = Modifier
                            .weight(1f)
                            .height(52.dp),
                    ) {
                        Text(strings.refreshButton)
                    }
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

        if (state.statusMessage != null) {
            item {
                Card(
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.primaryContainer,
                    ),
                ) {
                    Text(
                        text = state.statusMessage.orEmpty(),
                        modifier = Modifier.padding(12.dp),
                        color = MaterialTheme.colorScheme.onPrimaryContainer,
                    )
                }
            }
        }

        if (state.errorMessage != null && !state.isOfflineFallback) {
            item {
                Card(
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.errorContainer,
                    ),
                ) {
                    Text(
                        text = state.errorMessage.orEmpty(),
                        modifier = Modifier.padding(12.dp),
                        color = MaterialTheme.colorScheme.onErrorContainer,
                    )
                }
            }
        }

        state.requestMeta?.let { meta ->
            item {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Text(
                            text = "${meta.quantity}x ${meta.resourceName}",
                            style = MaterialTheme.typography.titleMedium,
                        )
                        Text(
                            text = "${meta.requestingHospitalName} • ${meta.urgency.uppercase()} • ${meta.status.uppercase()}",
                            style = MaterialTheme.typography.bodyMedium,
                        )
                        Text(
                            text = "Broadcast radius: ${meta.currentRadiusKm} km",
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
        }

        if (state.isLoading && state.acceptedHospitals.isEmpty()) {
            item {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.Center,
                ) {
                    CircularProgressIndicator()
                }
            }
        } else if (state.acceptedHospitals.isEmpty()) {
            item {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Text(
                        text = strings.noAcceptancesYet,
                        modifier = Modifier.padding(16.dp),
                        style = MaterialTheme.typography.bodyLarge,
                    )
                }
            }
        } else {
            items(state.acceptedHospitals, key = { it.responseId }) { hosp ->
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                    ) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween,
                        ) {
                            Text(
                                text = hosp.hospitalName,
                                style = MaterialTheme.typography.titleMedium,
                                modifier = Modifier.weight(1f),
                            )
                            if (hosp.isChosen) {
                                AssistChip(
                                    onClick = {},
                                    label = { Text(strings.hospitalChosenBadge) },
                                )
                            }
                        }

                        Text(
                            text = "${hosp.distanceKm} ${strings.distanceKmSuffix} • ${hosp.etaMinutes ?: "-"} ${strings.etaMinSuffix}",
                            style = MaterialTheme.typography.bodyLarge,
                            color = MaterialTheme.colorScheme.primary,
                        )

                        if (!hosp.note.isNullOrBlank()) {
                            Text(
                                text = hosp.note,
                                style = MaterialTheme.typography.bodyMedium,
                            )
                        }

                        Text(
                            text = "${hosp.hospitalAddress} • ${hosp.hospitalContact}",
                            style = MaterialTheme.typography.bodySmall,
                        )

                        val alreadyChosen = state.requestMeta?.chosenHospitalId != null
                        Button(
                            onClick = { viewModel.chooseHospital(hosp.hospitalId) },
                            enabled = !alreadyChosen && state.isChoosingHospitalId == null,
                            modifier = Modifier
                                .fillMaxWidth()
                                .height(56.dp),
                        ) {
                            if (state.isChoosingHospitalId == hosp.hospitalId) {
                                CircularProgressIndicator(
                                    color = MaterialTheme.colorScheme.onPrimary,
                                    strokeWidth = 2.dp,
                                )
                            } else {
                                Text(
                                    text = if (hosp.isChosen) {
                                        strings.hospitalChosenBadge
                                    } else {
                                        strings.chooseHospitalButton
                                    },
                                    style = MaterialTheme.typography.labelLarge,
                                )
                            }
                        }
                    }
                }
            }
        }
    }
}
