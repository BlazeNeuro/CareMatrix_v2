package `in`.medilink.patient.ui.consents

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
import androidx.compose.material3.ButtonDefaults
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
fun ConsentScreen(
    viewModel: ConsentViewModel = hiltViewModel(),
) {
    val strings = LocalAppStrings.current
    val state by viewModel.uiState.collectAsStateWithLifecycle()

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
                    text = strings.consentsTitle,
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

        if (state.isLoading && state.consents.isEmpty()) {
            item { CircularProgressIndicator() }
        } else if (state.consents.isEmpty()) {
            item {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Text(
                        text = strings.consentsEmpty,
                        modifier = Modifier.padding(16.dp),
                        style = MaterialTheme.typography.bodyLarge,
                    )
                }
            }
        } else {
            items(state.consents, key = { it.id }) { consent ->
                val isRevoked = consent.status == "revoked"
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
                                text = consent.hospitalName,
                                style = MaterialTheme.typography.titleMedium,
                                modifier = Modifier.weight(1f),
                            )
                            AssistChip(
                                onClick = {},
                                label = {
                                    Text(
                                        if (isRevoked) strings.revokedBadge else strings.activeConsentBadge,
                                    )
                                },
                            )
                        }

                        Text(
                            text = "Purpose: ${consent.purpose}",
                            style = MaterialTheme.typography.bodyMedium,
                        )
                        Text(
                            text = "Scope: ${consent.scope}",
                            style = MaterialTheme.typography.bodySmall,
                        )
                        Text(
                            text = "Expires: ${consent.expiresAt}",
                            style = MaterialTheme.typography.bodySmall,
                        )

                        if (!isRevoked) {
                            Button(
                                onClick = { viewModel.revokeConsent(consent.id) },
                                enabled = state.revokingConsentId == null,
                                colors = ButtonDefaults.buttonColors(
                                    containerColor = MaterialTheme.colorScheme.error,
                                ),
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .height(54.dp),
                            ) {
                                if (state.revokingConsentId == consent.id) {
                                    CircularProgressIndicator(
                                        color = MaterialTheme.colorScheme.onError,
                                        strokeWidth = 2.dp,
                                    )
                                } else {
                                    Text(
                                        text = strings.revokeButton,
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
}
