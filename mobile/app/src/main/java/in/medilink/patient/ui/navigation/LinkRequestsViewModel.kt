package `in`.medilink.patient.ui.navigation

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import `in`.medilink.patient.data.prefs.PatientPreferences
import `in`.medilink.patient.data.remote.PatientLinkRequestDto
import `in`.medilink.patient.data.repository.PatientRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import javax.inject.Inject

data class LinkRequestsUiState(
    val pendingLink: PatientLinkRequestDto? = null,
    val isSubmitting: Boolean = false,
    val statusMessage: String? = null,
    val errorMessage: String? = null,
)

@HiltViewModel
class LinkRequestsViewModel @Inject constructor(
    private val repository: PatientRepository,
    private val preferences: PatientPreferences,
) : ViewModel() {

    private val _uiState = MutableStateFlow(LinkRequestsUiState())
    val uiState: StateFlow<LinkRequestsUiState> = _uiState.asStateFlow()

    fun refreshPendingLinks() {
        val session = preferences.state.value
        val patientId = session.patientId ?: return
        if (session.accessToken.isNullOrBlank()) return

        viewModelScope.launch {
            repository.getPendingLinkRequests(patientId).onSuccess { links ->
                _uiState.value = _uiState.value.copy(
                    pendingLink = links.firstOrNull(),
                )
            }
        }
    }

    fun respond(accept: Boolean) {
        val link = _uiState.value.pendingLink ?: return
        val patientId = preferences.state.value.patientId ?: return
        if (_uiState.value.isSubmitting) return

        viewModelScope.launch {
            _uiState.value = _uiState.value.copy(isSubmitting = true, errorMessage = null)
            repository.respondToLinkRequest(
                linkId = link.id,
                accept = accept,
                patientId = patientId,
            ).onSuccess {
                val msg = if (accept) {
                    "Linked with ${link.hospitalName}. Hospital can now view & add reports."
                } else {
                    "Declined link request from ${link.hospitalName}."
                }
                _uiState.value = _uiState.value.copy(
                    pendingLink = null,
                    isSubmitting = false,
                    statusMessage = msg,
                )
            }.onFailure { err ->
                _uiState.value = _uiState.value.copy(
                    isSubmitting = false,
                    errorMessage = err.message ?: "Unable to submit response",
                )
            }
        }
    }

    fun clearMessages() {
        _uiState.value = _uiState.value.copy(statusMessage = null, errorMessage = null)
    }
}
