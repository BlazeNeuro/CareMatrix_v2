package `in`.medilink.patient

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.lifecycle.lifecycleScope
import dagger.hilt.android.AndroidEntryPoint
import `in`.medilink.patient.data.auth.PkceAuthManager
import `in`.medilink.patient.data.prefs.PatientPreferences
import `in`.medilink.patient.ui.navigation.MediLinkNavRoot
import `in`.medilink.patient.ui.theme.MediLinkTheme
import kotlinx.coroutines.launch
import javax.inject.Inject

@AndroidEntryPoint
class MainActivity : ComponentActivity() {

    @Inject
    lateinit var preferences: PatientPreferences

    @Inject
    lateinit var pkceAuthManager: PkceAuthManager

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        handleOAuthRedirect(intent)
        setContent {
            MediLinkTheme {
                MediLinkNavRoot(preferences = preferences)
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleOAuthRedirect(intent)
    }

    private fun handleOAuthRedirect(intent: Intent?) {
        val uri = intent?.data ?: return
        if (uri.scheme == "in.medilink.patient" && uri.host == "oauth2redirect") {
            val code = uri.getQueryParameter("code") ?: return
            val state = uri.getQueryParameter("state")
            lifecycleScope.launch {
                pkceAuthManager.exchangeAuthorizationCode(
                    code = code,
                    returnedState = state,
                )
            }
        }
    }
}
