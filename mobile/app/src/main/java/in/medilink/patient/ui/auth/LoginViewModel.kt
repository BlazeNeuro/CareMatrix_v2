package `in`.medilink.patient.ui.auth

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import dagger.hilt.android.lifecycle.HiltViewModel
import `in`.medilink.patient.data.auth.PkceAuthManager
import `in`.medilink.patient.data.prefs.AppLanguage
import `in`.medilink.patient.data.prefs.PatientPreferences
import `in`.medilink.patient.data.repository.PatientRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import javax.inject.Inject

data class LoginUiState(
    val phone: String = "+919810000001",
    val name: String = "",
    val abhaId: String = "",
    val otp: String = "123456",
    val baseUrl: String = "",
    val isLoading: Boolean = false,
    val errorMessage: String? = null,
    val signedIn: Boolean = false,
)

@HiltViewModel
class LoginViewModel @Inject constructor(
    private val repository: PatientRepository,
    private val preferences: PatientPreferences,
    private val pkceAuthManager: PkceAuthManager,
) : ViewModel() {

    private val _uiState = MutableStateFlow(
        LoginUiState(
            phone = preferences.state.value.phone ?: "+919810000001",
            name = preferences.state.value.patientName ?: "",
            baseUrl = preferences.state.value.baseUrl,
        )
    )
    val uiState: StateFlow<LoginUiState> = _uiState.asStateFlow()

    init {
        viewModelScope.launch {
            preferences.state.collectLatest { session ->
                if (!session.accessToken.isNullOrBlank() && !_uiState.value.signedIn) {
                    _uiState.value = _uiState.value.copy(signedIn = true, isLoading = false)
                }
            }
        }
    }

    fun updatePhone(value: String) {
        _uiState.value = _uiState.value.copy(phone = value, errorMessage = null)
    }

    fun updateName(value: String) {
        _uiState.value = _uiState.value.copy(name = value)
    }

    fun updateAbhaId(value: String) {
        _uiState.value = _uiState.value.copy(abhaId = value)
    }

    fun updateOtp(value: String) {
        _uiState.value = _uiState.value.copy(otp = value, errorMessage = null)
    }

    fun updateBaseUrl(value: String) {
        _uiState.value = _uiState.value.copy(baseUrl = value, errorMessage = null)
    }

    fun setLanguage(language: AppLanguage) {
        preferences.setLanguage(language)
    }

    fun buildKeycloakAuthorizeUri(): String {
        val currentUrl = _uiState.value.baseUrl.trim()
        if (currentUrl.isNotBlank()) {
            preferences.setBaseUrl(currentUrl)
        }
        return pkceAuthManager.createAndPersistAuthorizeUrl()
    }

    fun submitLogin() {
        val current = _uiState.value
        if (current.baseUrl.isNotBlank()) {
            preferences.setBaseUrl(current.baseUrl)
        }
        if (current.phone.trim().length < 8) {
            _uiState.value = current.copy(errorMessage = "Enter a valid phone number.")
            return
        }
        if (current.otp.trim().length < 4) {
            _uiState.value = current.copy(errorMessage = "Enter the 6-digit OTP (dev: 123456).")
            return
        }

        viewModelScope.launch {
            _uiState.value = _uiState.value.copy(isLoading = true, errorMessage = null)
            val result = repository.loginWithOtp(
                phone = current.phone,
                otp = current.otp,
                name = current.name,
                abhaId = current.abhaId,
            )
            result.onSuccess { auth ->
                preferences.saveSession(
                    patientId = auth.profile.id,
                    name = auth.profile.name,
                    phone = auth.profile.phone,
                    patientUid = auth.uid,
                    accessToken = auth.accessToken,
                )
                _uiState.value = _uiState.value.copy(isLoading = false, signedIn = true)
            }.onFailure { err ->
                _uiState.value = _uiState.value.copy(
                    isLoading = false,
                    errorMessage = err.message ?: "Unable to verify OTP.",
                )
            }
        }
    }
}
