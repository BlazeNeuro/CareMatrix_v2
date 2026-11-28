package `in`.medilink.patient.ui.reports

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import `in`.medilink.patient.data.local.ReportEntity
import `in`.medilink.patient.data.prefs.PatientPreferences
import `in`.medilink.patient.data.repository.PatientRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import javax.inject.Inject

data class ReportsUiState(
    val reports: List<ReportEntity> = emptyList(),
    val selectedReport: ReportEntity? = null,
    val isLoading: Boolean = false,
    val isOfflineFallback: Boolean = false,
    val errorMessage: String? = null,
)

@HiltViewModel
class ReportsViewModel @Inject constructor(
    private val repository: PatientRepository,
    private val preferences: PatientPreferences,
) : ViewModel() {

    private val _uiState = MutableStateFlow(ReportsUiState())
    val uiState: StateFlow<ReportsUiState> = _uiState.asStateFlow()

    init {
        val patientId = preferences.state.value.patientId
        if (!patientId.isNullOrBlank()) {
            viewModelScope.launch {
                repository.observeReports(patientId).collect { list ->
                    _uiState.value = _uiState.value.copy(reports = list)
                }
            }
            refresh()
        }
    }

    fun refresh() {
        val patientId = preferences.state.value.patientId ?: return
        viewModelScope.launch {
            _uiState.value = _uiState.value.copy(isLoading = true, errorMessage = null)
            repository.refreshReports(patientId)
                .onSuccess {
                    _uiState.value = _uiState.value.copy(
                        isLoading = false,
                        isOfflineFallback = false,
                    )
                }
                .onFailure { err ->
                    _uiState.value = _uiState.value.copy(
                        isLoading = false,
                        isOfflineFallback = true,
                        errorMessage = err.message ?: "Unable to sync reports.",
                    )
                }
        }
    }

    fun selectReport(report: ReportEntity?) {
        _uiState.value = _uiState.value.copy(selectedReport = report)
    }
}
