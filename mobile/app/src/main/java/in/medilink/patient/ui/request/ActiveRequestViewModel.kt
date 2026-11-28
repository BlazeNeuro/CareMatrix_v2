package `in`.medilink.patient.ui.request

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import `in`.medilink.patient.data.fcm.AlertSignalBus
import `in`.medilink.patient.data.local.AcceptedHospitalEntity
import `in`.medilink.patient.data.local.ActiveRequestEntity
import `in`.medilink.patient.data.prefs.PatientPreferences
import `in`.medilink.patient.data.repository.PatientRepository
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import retrofit2.HttpException
import javax.inject.Inject

data class ActiveRequestUiState(
    val requestIdInput: String = "",
    val requestMeta: ActiveRequestEntity? = null,
    val acceptedHospitals: List<AcceptedHospitalEntity> = emptyList(),
    val isLoading: Boolean = false,
    val isChoosingHospitalId: String? = null,
    val isOfflineFallback: Boolean = false,
    val statusMessage: String? = null,
    val errorMessage: String? = null,
)

@HiltViewModel
class ActiveRequestViewModel @Inject constructor(
    private val repository: PatientRepository,
    private val preferences: PatientPreferences,
    private val alertSignalBus: AlertSignalBus,
) : ViewModel() {

    private val _uiState = MutableStateFlow(
        ActiveRequestUiState(requestIdInput = preferences.state.value.activeRequestId)
    )
    val uiState: StateFlow<ActiveRequestUiState> = _uiState.asStateFlow()

    private var observeJob: Job? = null
    private var pollingJob: Job? = null

    init {
        val initialId = preferences.state.value.activeRequestId
        if (initialId.isNotBlank()) {
            trackRequest(initialId)
        }

        // Listen for live FCM push notifications triggering an immediate refresh
        viewModelScope.launch {
            alertSignalBus.requestUpdates.collect { pushedRequestId ->
                if (pushedRequestId == _uiState.value.requestIdInput && pushedRequestId.isNotBlank()) {
                    refreshNow()
                }
            }
        }
    }

    fun updateRequestIdInput(value: String) {
        _uiState.value = _uiState.value.copy(requestIdInput = value, errorMessage = null)
    }

    fun trackRequest(requestId: String = _uiState.value.requestIdInput) {
        val cleaned = requestId.trim()
        if (cleaned.isBlank()) {
            _uiState.value = _uiState.value.copy(errorMessage = "Enter an emergency request ID.")
            return
        }
        preferences.setActiveRequestId(cleaned)
        _uiState.value = _uiState.value.copy(requestIdInput = cleaned, errorMessage = null)

        observeJob?.cancel()
        observeJob = viewModelScope.launch {
            combine(
                repository.observeRequestMeta(cleaned),
                repository.observeAcceptedHospitals(cleaned),
            ) { meta, hospitals ->
                meta to hospitals
            }.collect { (meta, hospitals) ->
                _uiState.value = _uiState.value.copy(
                    requestMeta = meta,
                    acceptedHospitals = hospitals,
                )
            }
        }

        startPolling(cleaned)
    }

    private fun startPolling(requestId: String) {
        pollingJob?.cancel()
        pollingJob = viewModelScope.launch {
            while (isActive) {
                refreshInternal(requestId)
                val intervalMs = preferences.state.value.pollingSeconds * 1000L
                delay(intervalMs)
            }
        }
    }

    fun stopPolling() {
        pollingJob?.cancel()
        pollingJob = null
        observeJob?.cancel()
        observeJob = null
    }

    fun refreshNow() {
        val id = _uiState.value.requestIdInput.trim()
        if (id.isBlank()) {
            return
        }
        viewModelScope.launch {
            refreshInternal(id)
        }
    }

    private suspend fun refreshInternal(requestId: String) {
        _uiState.value = _uiState.value.copy(isLoading = true)
        val result = repository.refreshRequestResponses(requestId)
        result.onSuccess {
            _uiState.value = _uiState.value.copy(
                isLoading = false,
                isOfflineFallback = false,
                errorMessage = null,
            )
        }.onFailure { err ->
            val isNetworkError = err !is HttpException
            _uiState.value = _uiState.value.copy(
                isLoading = false,
                isOfflineFallback = isNetworkError,
                errorMessage = err.message ?: "Network error while syncing request.",
            )
        }
    }

    fun chooseHospital(hospitalId: String) {
        val patientId = preferences.state.value.patientId
        val requestId = _uiState.value.requestIdInput.trim()
        if (patientId.isNullOrBlank() || requestId.isBlank()) {
            _uiState.value = _uiState.value.copy(
                errorMessage = "Please sign in and select an active request first.",
            )
            return
        }

        viewModelScope.launch {
            _uiState.value = _uiState.value.copy(
                isChoosingHospitalId = hospitalId,
                errorMessage = null,
                statusMessage = null,
            )
            val result = repository.chooseHospital(
                requestId = requestId,
                patientId = patientId,
                hospitalId = hospitalId,
            )
            result.onSuccess { chosenName ->
                _uiState.value = _uiState.value.copy(
                    isChoosingHospitalId = null,
                    statusMessage = "Confirmed: $chosenName",
                )
            }.onFailure { err ->
                _uiState.value = _uiState.value.copy(
                    isChoosingHospitalId = null,
                    errorMessage = err.message ?: "Unable to select hospital.",
                )
            }
        }
    }
}
