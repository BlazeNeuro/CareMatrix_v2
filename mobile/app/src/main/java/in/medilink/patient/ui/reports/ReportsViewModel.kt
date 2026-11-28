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
import retrofit2.HttpException
import javax.inject.Inject

data class ReportsUiState(
    val reports: List<ReportEntity> = emptyList(),
    val selectedReport: ReportEntity? = null,
    val isLoading: Boolean = false,
    val isOfflineFallback: Boolean = false,
    val errorMessage: String? = null,
    val attachmentReportId: String? = null,
    val attachmentBytes: ByteArray? = null,
    val loadingAttachment: Boolean = false,
    val attachmentError: String? = null,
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
                    val currentSelected = _uiState.value.selectedReport
                    val refreshedSelected = currentSelected?.let { sel ->
                        list.firstOrNull { it.id == sel.id } ?: sel
                    }
                    _uiState.value = _uiState.value.copy(
                        reports = list,
                        selectedReport = refreshedSelected,
                    )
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
                    val isNetworkError = err !is HttpException
                    _uiState.value = _uiState.value.copy(
                        isLoading = false,
                        isOfflineFallback = isNetworkError,
                        errorMessage = if (isNetworkError) null else (err.message ?: "Unable to sync reports."),
                    )
                }
        }
    }

    fun selectReport(report: ReportEntity?) {
        _uiState.value = _uiState.value.copy(
            selectedReport = report,
            attachmentReportId = null,
            attachmentBytes = null,
            loadingAttachment = false,
            attachmentError = null,
        )
        if (report != null && hasViewableAttachment(report)) {
            loadAttachment(report)
        }
    }

    fun retryAttachment() {
        val selected = _uiState.value.selectedReport ?: return
        if (hasViewableAttachment(selected)) {
            loadAttachment(selected)
        }
    }

    private fun hasViewableAttachment(report: ReportEntity): Boolean =
        !report.originalFilename.isNullOrBlank() &&
            report.originalFilename != "clinical-note.json"

    private fun loadAttachment(report: ReportEntity) {
        val patientId = preferences.state.value.patientId ?: return
        viewModelScope.launch {
            _uiState.value = _uiState.value.copy(
                attachmentReportId = report.id,
                attachmentBytes = null,
                loadingAttachment = true,
                attachmentError = null,
            )
            repository.downloadReportAttachment(reportId = report.id, patientId = patientId)
                .onSuccess { bytes ->
                    if (_uiState.value.selectedReport?.id == report.id) {
                        _uiState.value = _uiState.value.copy(
                            attachmentReportId = report.id,
                            attachmentBytes = bytes,
                            loadingAttachment = false,
                            attachmentError = null,
                        )
                    }
                }
                .onFailure { err ->
                    if (_uiState.value.selectedReport?.id == report.id) {
                        _uiState.value = _uiState.value.copy(
                            loadingAttachment = false,
                            attachmentError = err.message ?: "Unable to load attachment.",
                        )
                    }
                }
        }
    }
}
