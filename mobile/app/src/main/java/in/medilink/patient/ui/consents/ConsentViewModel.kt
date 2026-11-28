package `in`.medilink.patient.ui.consents

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import `in`.medilink.patient.data.local.ConsentEntity
import `in`.medilink.patient.data.prefs.PatientPreferences
import `in`.medilink.patient.data.repository.PatientRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import retrofit2.HttpException
import javax.inject.Inject

data class ConsentUiState(
    val consents: List<ConsentEntity> = emptyList(),
    val isLoading: Boolean = false,
    val revokingConsentId: String? = null,
    val isOfflineFallback: Boolean = false,
    val errorMessage: String? = null,
)

@HiltViewModel
class ConsentViewModel @Inject constructor(
    private val repository: PatientRepository,
    private val preferences: PatientPreferences,
) : ViewModel() {

    private val _uiState = MutableStateFlow(ConsentUiState())
    val uiState: StateFlow<ConsentUiState> = _uiState.asStateFlow()

    init {
        val patientId = preferences.state.value.patientId
        if (!patientId.isNullOrBlank()) {
            viewModelScope.launch {
                repository.observeConsents(patientId).collect { list ->
                    _uiState.value = _uiState.value.copy(consents = list)
                }
            }
            refresh()
        }
    }

    fun refresh() {
        val patientId = preferences.state.value.patientId ?: return
        viewModelScope.launch {
            _uiState.value = _uiState.value.copy(isLoading = true, errorMessage = null)
            repository.refreshConsents(patientId)
                .onSuccess {
                    _uiState.value = _uiState.value.copy(
                        isLoading = false,
                        isOfflineFallback = false,
                    )
                }
                .onFailure { err ->
                    val isNetworkError = err !is HttpException
                    _uiState.value = _uiState.value.copy(
                        isLoading = false,
                        isOfflineFallback = isNetworkError,
                        errorMessage = if (isNetworkError) null else (err.message ?: "Unable to sync consents."),
                    )
                }
        }
    }

    fun revokeConsent(consentId: String) {
        val patientId = preferences.state.value.patientId ?: return
        viewModelScope.launch {
            _uiState.value = _uiState.value.copy(
                revokingConsentId = consentId,
                errorMessage = null,
            )
            repository.revokeConsent(consentId = consentId, patientId = patientId)
                .onSuccess {
                    _uiState.value = _uiState.value.copy(revokingConsentId = null)
                }
                .onFailure { err ->
                    _uiState.value = _uiState.value.copy(
                        revokingConsentId = null,
                        errorMessage = err.message ?: "Unable to revoke consent.",
                    )
                }
        }
    }
}
