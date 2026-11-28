package `in`.medilink.patient.data.prefs

import android.content.Context
import android.content.SharedPreferences
import android.os.Build
import dagger.hilt.android.qualifiers.ApplicationContext
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import javax.inject.Inject
import javax.inject.Singleton

enum class AppLanguage(val code: String) {
    ENGLISH("en"),
    HINDI("hi"),
}

data class PatientSessionState(
    val patientId: String? = null,
    val patientUid: String? = null,
    val patientName: String? = null,
    val phone: String? = null,
    val accessToken: String? = null,
    val activeRequestId: String = "",
    val language: AppLanguage = AppLanguage.ENGLISH,
    val baseUrl: String = DEFAULT_BASE_URL,
    val pollingSeconds: Int = 5,
) {
    companion object {
        const val DEFAULT_BASE_URL = "http://127.0.0.1:8000/"

        fun defaultBaseUrlForDevice(): String {
            val fingerprint = Build.FINGERPRINT ?: ""
            val model = Build.MODEL ?: ""
            val product = Build.PRODUCT ?: ""
            val isEmulator = fingerprint.startsWith("generic") ||
                fingerprint.startsWith("unknown") ||
                model.contains("google_sdk") ||
                model.contains("Emulator") ||
                model.contains("Android SDK built for x86") ||
                product.contains("sdk") ||
                product.contains("emulator")
            return if (isEmulator) "http://10.0.2.2:8000/" else DEFAULT_BASE_URL
        }
    }
}

@Singleton
class PatientPreferences internal constructor(
    private val prefs: SharedPreferences,
) {
    @Inject
    constructor(@ApplicationContext context: Context) : this(
        context.getSharedPreferences("medilink_patient_prefs", Context.MODE_PRIVATE),
    )

    private val _state = MutableStateFlow(loadInitial())
    val state: StateFlow<PatientSessionState> = _state.asStateFlow()

    private fun loadInitial(): PatientSessionState {
        val langCode = prefs.getString(KEY_LANGUAGE, AppLanguage.ENGLISH.code)
        val lang = AppLanguage.entries.firstOrNull { it.code == langCode } ?: AppLanguage.ENGLISH
        val defaultUrl = PatientSessionState.defaultBaseUrlForDevice()
        return PatientSessionState(
            patientId = prefs.getString(KEY_PATIENT_ID, null),
            patientUid = prefs.getString(KEY_PATIENT_UID, null),
            patientName = prefs.getString(KEY_PATIENT_NAME, null),
            phone = prefs.getString(KEY_PHONE, null),
            accessToken = prefs.getString(KEY_ACCESS_TOKEN, null),
            activeRequestId = prefs.getString(KEY_ACTIVE_REQUEST_ID, "") ?: "",
            language = lang,
            baseUrl = prefs.getString(KEY_BASE_URL, defaultUrl) ?: defaultUrl,
            pollingSeconds = prefs.getInt(KEY_POLLING_SECONDS, 5),
        )
    }

    fun saveSession(
        patientId: String,
        name: String,
        phone: String,
        patientUid: String? = null,
        accessToken: String? = null,
    ) {
        val editor = prefs.edit()
            .putString(KEY_PATIENT_ID, patientId)
            .putString(KEY_PATIENT_NAME, name)
            .putString(KEY_PHONE, phone)
        if (!patientUid.isNullOrBlank()) {
            editor.putString(KEY_PATIENT_UID, patientUid)
        }
        if (!accessToken.isNullOrBlank()) {
            editor.putString(KEY_ACCESS_TOKEN, accessToken)
        }
        editor.apply()
        _state.value = _state.value.copy(
            patientId = patientId,
            patientUid = patientUid?.takeIf { it.isNotBlank() } ?: _state.value.patientUid,
            patientName = name,
            phone = phone,
            accessToken = accessToken?.takeIf { it.isNotBlank() } ?: _state.value.accessToken,
        )
    }

    fun setActiveRequestId(requestId: String) {
        val trimmed = requestId.trim()
        prefs.edit().putString(KEY_ACTIVE_REQUEST_ID, trimmed).apply()
        _state.value = _state.value.copy(activeRequestId = trimmed)
    }

    fun setLanguage(language: AppLanguage) {
        prefs.edit().putString(KEY_LANGUAGE, language.code).apply()
        _state.value = _state.value.copy(language = language)
    }

    fun setBaseUrl(url: String) {
        val normalized = url.trim().let { if (it.endsWith("/")) it else "$it/" }
        prefs.edit().putString(KEY_BASE_URL, normalized).apply()
        _state.value = _state.value.copy(baseUrl = normalized)
    }

    fun setPollingSeconds(seconds: Int) {
        val clamped = seconds.coerceIn(3, 60)
        prefs.edit().putInt(KEY_POLLING_SECONDS, clamped).apply()
        _state.value = _state.value.copy(pollingSeconds = clamped)
    }

    fun savePendingPkce(verifier: String, state: String) {
        prefs.edit()
            .putString(KEY_PKCE_VERIFIER, verifier)
            .putString(KEY_PKCE_STATE, state)
            .apply()
    }

    fun consumePendingPkce(): Pair<String, String>? {
        val verifier = prefs.getString(KEY_PKCE_VERIFIER, null)
        val state = prefs.getString(KEY_PKCE_STATE, null)
        prefs.edit()
            .remove(KEY_PKCE_VERIFIER)
            .remove(KEY_PKCE_STATE)
            .apply()
        if (verifier.isNullOrBlank() || state.isNullOrBlank()) {
            return null
        }
        return verifier to state
    }

    fun saveAccessToken(
        accessToken: String,
        patientId: String? = null,
        name: String? = null,
        phone: String? = null,
    ) {
        val editor = prefs.edit().putString(KEY_ACCESS_TOKEN, accessToken)
        if (!patientId.isNullOrBlank()) {
            editor.putString(KEY_PATIENT_ID, patientId)
        }
        if (!name.isNullOrBlank()) {
            editor.putString(KEY_PATIENT_NAME, name)
        }
        if (!phone.isNullOrBlank()) {
            editor.putString(KEY_PHONE, phone)
        }
        editor.apply()
        _state.value = _state.value.copy(
            accessToken = accessToken,
            patientId = patientId ?: _state.value.patientId,
            patientName = name ?: _state.value.patientName,
            phone = phone ?: _state.value.phone,
        )
    }

    fun signOut() {
        prefs.edit()
            .remove(KEY_PATIENT_ID)
            .remove(KEY_PATIENT_UID)
            .remove(KEY_PATIENT_NAME)
            .remove(KEY_PHONE)
            .remove(KEY_ACCESS_TOKEN)
            .apply()
        _state.value = _state.value.copy(
            patientId = null,
            patientUid = null,
            patientName = null,
            phone = null,
            accessToken = null,
        )
    }

    fun expireAccessToken() {
        prefs.edit().remove(KEY_ACCESS_TOKEN).apply()
        _state.value = _state.value.copy(accessToken = null)
    }

    private companion object {
        const val KEY_PATIENT_ID = "patient_id"
        const val KEY_PATIENT_UID = "patient_uid"
        const val KEY_PATIENT_NAME = "patient_name"
        const val KEY_PHONE = "phone"
        const val KEY_ACCESS_TOKEN = "access_token"
        const val KEY_PKCE_VERIFIER = "pkce_verifier"
        const val KEY_PKCE_STATE = "pkce_state"
        const val KEY_ACTIVE_REQUEST_ID = "active_request_id"
        const val KEY_LANGUAGE = "language"
        const val KEY_BASE_URL = "base_url"
        const val KEY_POLLING_SECONDS = "polling_seconds"
    }
}
