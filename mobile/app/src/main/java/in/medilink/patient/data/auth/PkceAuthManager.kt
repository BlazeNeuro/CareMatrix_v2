package `in`.medilink.patient.data.auth

import com.google.gson.JsonObject
import com.google.gson.JsonParser
import `in`.medilink.patient.data.prefs.PatientPreferences
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.FormBody
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.OkHttpClient
import okhttp3.Request
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import javax.inject.Inject
import javax.inject.Singleton

data class PkceTokenResult(
    val accessToken: String,
    val expiresInSeconds: Long,
    val patientId: String?,
    val name: String?,
    val phone: String?,
)

@Singleton
class PkceAuthManager @Inject constructor(
    private val okHttpClient: OkHttpClient,
    private val preferences: PatientPreferences,
) {
    private val random = SecureRandom()

    fun generateCodeVerifier(): String {
        val bytes = ByteArray(48)
        random.nextBytes(bytes)
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
    }

    fun generateOAuthState(): String {
        val bytes = ByteArray(16)
        random.nextBytes(bytes)
        return Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)
    }

    fun computeS256Challenge(verifier: String): String {
        val digest = MessageDigest.getInstance("SHA-256")
            .digest(verifier.toByteArray(Charsets.UTF_8))
        return Base64.getUrlEncoder().withoutPadding().encodeToString(digest)
    }

    fun keycloakBaseUrlFromApi(apiBaseUrl: String): String {
        val parsed = apiBaseUrl.toHttpUrlOrNull() ?: return DEFAULT_KEYCLOAK_URL
        return parsed.newBuilder()
            .port(8080)
            .encodedPath("/")
            .query(null)
            .build()
            .toString()
            .trimEnd('/')
    }

    fun buildPatientsAuthorizeUrl(
        keycloakBaseUrl: String,
        codeChallenge: String,
        state: String,
        redirectUri: String = REDIRECT_URI,
    ): String {
        val cleanBase = keycloakBaseUrl.trimEnd('/')
        val baseUrl = "$cleanBase/realms/$PATIENTS_REALM/protocol/openid-connect/auth"
        return baseUrl.toHttpUrlOrNull()!!.newBuilder()
            .addQueryParameter("client_id", CLIENT_ID)
            .addQueryParameter("response_type", "code")
            .addQueryParameter("redirect_uri", redirectUri)
            .addQueryParameter("scope", DEFAULT_SCOPES)
            .addQueryParameter("state", state)
            .addQueryParameter("code_challenge", codeChallenge)
            .addQueryParameter("code_challenge_method", "S256")
            .build()
            .toString()
    }

    fun createAndPersistAuthorizeUrl(): String {
        val verifier = generateCodeVerifier()
        val state = generateOAuthState()
        val challenge = computeS256Challenge(verifier)
        preferences.savePendingPkce(verifier, state)
        val kcBase = keycloakBaseUrlFromApi(preferences.state.value.baseUrl)
        return buildPatientsAuthorizeUrl(
            keycloakBaseUrl = kcBase,
            codeChallenge = challenge,
            state = state,
        )
    }

    suspend fun exchangeAuthorizationCode(
        code: String,
        returnedState: String?,
        keycloakBaseUrl: String = keycloakBaseUrlFromApi(preferences.state.value.baseUrl),
        redirectUri: String = REDIRECT_URI,
    ): Result<PkceTokenResult> = withContext(Dispatchers.IO) {
        runCatching {
            val (verifier, expectedState) = preferences.consumePendingPkce()
                ?: throw IllegalStateException("No pending PKCE sign-in transaction.")

            if (returnedState.isNullOrBlank() || returnedState != expectedState) {
                throw IllegalStateException("OAuth state mismatch during PKCE callback.")
            }

            val tokenUrl = "${keycloakBaseUrl.trimEnd('/')}/realms/$PATIENTS_REALM/protocol/openid-connect/token"
            val form = FormBody.Builder()
                .add("grant_type", "authorization_code")
                .add("client_id", CLIENT_ID)
                .add("code", code)
                .add("redirect_uri", redirectUri)
                .add("code_verifier", verifier)
                .build()

            val request = Request.Builder()
                .url(tokenUrl)
                .post(form)
                .build()

            okHttpClient.newCall(request).execute().use { response ->
                val rawBody = response.body?.string().orEmpty()
                if (!response.isSuccessful) {
                    throw IllegalStateException("Keycloak token exchange failed (${response.code}): $rawBody")
                }
                val json = JsonParser.parseString(rawBody).asJsonObject
                val accessToken = json.get("access_token")?.asString.orEmpty()
                if (accessToken.isBlank()) {
                    throw IllegalStateException("Keycloak response missing access_token.")
                }
                val expiresIn = json.get("expires_in")?.takeIf { !it.isJsonNull }?.asLong ?: 900L
                val claims = decodeJwtPayload(accessToken)
                val patientId = claims.getStringOrNull("patient_id")
                    ?: claims.getStringOrNull("sub")
                    ?: ""
                val name = claims.getStringOrNull("name")
                    ?: claims.getStringOrNull("preferred_username")
                    ?: "MediLink Patient"
                val phone = claims.getStringOrNull("phone_number")

                preferences.saveAccessToken(
                    accessToken = accessToken,
                    patientId = patientId.ifBlank { null },
                    name = name,
                    phone = phone,
                )

                PkceTokenResult(
                    accessToken = accessToken,
                    expiresInSeconds = expiresIn,
                    patientId = patientId.ifBlank { null },
                    name = name,
                    phone = phone,
                )
            }
        }
    }

    private fun JsonObject.getStringOrNull(key: String): String? =
        get(key)?.takeIf { !it.isJsonNull }?.asString?.ifBlank { null }

    fun decodeJwtPayload(token: String): JsonObject {
        val parts = token.split(".")
        if (parts.size < 2) {
            return JsonObject()
        }
        val decoded = Base64.getUrlDecoder().decode(parts[1])
        return JsonParser.parseString(String(decoded, Charsets.UTF_8)).asJsonObject
    }

    companion object {
        const val PATIENTS_REALM = "patients"
        const val CLIENT_ID = "medilink-patient-app"
        const val REDIRECT_URI = "in.medilink.patient://oauth2redirect"
        const val DEFAULT_KEYCLOAK_URL = "http://10.0.2.2:8080"
        const val DEFAULT_SCOPES =
            "openid profile phone patient/Request.read patient/Request.write " +
                "patient/DiagnosticReport.read patient/Observation.read " +
                "patient/Consent.read patient/Consent.write"
    }
}
