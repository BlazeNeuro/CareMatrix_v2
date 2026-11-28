package `in`.medilink.patient.ui.settings

import androidx.lifecycle.ViewModel
import dagger.hilt.android.lifecycle.HiltViewModel
import `in`.medilink.patient.data.prefs.AppLanguage
import `in`.medilink.patient.data.prefs.PatientPreferences
import `in`.medilink.patient.data.prefs.PatientSessionState
import kotlinx.coroutines.flow.StateFlow
import javax.inject.Inject

@HiltViewModel
class SettingsViewModel @Inject constructor(
    private val preferences: PatientPreferences,
) : ViewModel() {

    val sessionState: StateFlow<PatientSessionState> = preferences.state

    fun setLanguage(language: AppLanguage) {
        preferences.setLanguage(language)
    }

    fun updateNetworkSettings(baseUrl: String, pollingSecondsText: String) {
        if (baseUrl.isNotBlank()) {
            preferences.setBaseUrl(baseUrl)
        }
        val parsed = pollingSecondsText.toIntOrNull()
        if (parsed != null) {
            preferences.setPollingSeconds(parsed)
        }
    }

    fun signOut() {
        preferences.signOut()
    }
}
