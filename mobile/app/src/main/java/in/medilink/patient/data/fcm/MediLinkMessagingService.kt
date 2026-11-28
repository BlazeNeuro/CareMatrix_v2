package `in`.medilink.patient.data.fcm

import com.google.firebase.messaging.FirebaseMessagingService
import com.google.firebase.messaging.RemoteMessage
import dagger.hilt.android.AndroidEntryPoint
import javax.inject.Inject

@AndroidEntryPoint
class MediLinkMessagingService : FirebaseMessagingService() {

    @Inject
    lateinit var alertSignalBus: AlertSignalBus

    override fun onMessageReceived(message: RemoteMessage) {
        super.onMessageReceived(message)
        val requestId = message.data["request_id"]
        if (!requestId.isNullOrBlank()) {
            alertSignalBus.emitRequestUpdate(requestId)
        }
    }

    override fun onNewToken(token: String) {
        super.onNewToken(token)
        // Token registration with backend will be wired once production FCM credentials are configured.
    }
}
