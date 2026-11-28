package `in`.medilink.patient.data.fcm

import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import javax.inject.Inject
import javax.inject.Singleton

/**
 * In-process reactive bus connecting FirebaseMessagingService push events
 * directly to active ViewModels for immediate UI refresh.
 */
@Singleton
class AlertSignalBus @Inject constructor() {
    private val _requestUpdates = MutableSharedFlow<String>(extraBufferCapacity = 16)
    val requestUpdates: SharedFlow<String> = _requestUpdates.asSharedFlow()

    fun emitRequestUpdate(requestId: String) {
        _requestUpdates.tryEmit(requestId)
    }
}
