package `in`.medilink.patient.ui.reports

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import androidx.compose.foundation.Image
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AttachFile
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.hilt.navigation.compose.hiltViewModel
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import `in`.medilink.patient.data.local.ReportEntity
import `in`.medilink.patient.ui.i18n.LocalAppStrings
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

private fun ReportEntity.hasAttachment(): Boolean =
    !originalFilename.isNullOrBlank() && originalFilename != "clinical-note.json"

private fun ReportEntity.isPdfAttachment(): Boolean =
    contentType?.equals("application/pdf", ignoreCase = true) == true ||
        originalFilename?.endsWith(".pdf", ignoreCase = true) == true

private fun formatFileSize(bytes: Int?): String {
    if (bytes == null) return ""
    if (bytes < 1024) return "$bytes B"
    if (bytes < 1024 * 1024) return "${bytes / 1024} KB"
    return String.format("%.1f MB", bytes / (1024f * 1024f))
}

@Composable
fun ReportsScreen(
    viewModel: ReportsViewModel = hiltViewModel(),
) {
    val strings = LocalAppStrings.current
    val state by viewModel.uiState.collectAsStateWithLifecycle()
    val selected = state.selectedReport

    if (selected != null) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            OutlinedButton(
                onClick = { viewModel.selectReport(null) },
                modifier = Modifier.height(48.dp),
            ) {
                Text(strings.backButton)
            }

            Card(modifier = Modifier.fillMaxWidth()) {
                Column(
                    modifier = Modifier.padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp),
                ) {
                    AssistChip(onClick = {}, label = { Text(strings.readOnlyBadge) })
                    Text(
                        text = selected.title,
                        style = MaterialTheme.typography.headlineSmall,
                    )
                    Text(
                        text = "${selected.hospitalName} • ${selected.fhirResourceType}",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.primary,
                    )
                    Text(
                        text = selected.summary,
                        style = MaterialTheme.typography.bodyLarge,
                    )
                    Text(
                        text = "Date: ${selected.reportDate}",
                        style = MaterialTheme.typography.bodySmall,
                    )
                    Text(
                        text = "SHA-256: ${selected.sha256Hash}",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }

            if (selected.hasAttachment()) {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(10.dp),
                    ) {
                        val sizeText = formatFileSize(selected.fileSizeBytes)
                            .takeIf { it.isNotBlank() }
                            ?.let { " ($it)" }
                            ?: ""
                        Text(
                            text = "Attached File: ${selected.originalFilename}$sizeText",
                            style = MaterialTheme.typography.titleMedium,
                        )

                        when {
                            state.loadingAttachment -> {
                                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                                    CircularProgressIndicator()
                                    Text(
                                        text = "Loading attachment...",
                                        style = MaterialTheme.typography.bodyMedium,
                                    )
                                }
                            }
                            state.attachmentError != null -> {
                                Text(
                                    text = state.attachmentError!!,
                                    color = MaterialTheme.colorScheme.error,
                                    style = MaterialTheme.typography.bodyMedium,
                                )
                                OutlinedButton(onClick = viewModel::retryAttachment) {
                                    Text("Retry Download")
                                }
                            }
                            state.attachmentBytes != null &&
                                state.attachmentReportId == selected.id -> {
                                if (selected.isPdfAttachment()) {
                                    PdfAttachmentPreview(
                                        bytes = state.attachmentBytes!!,
                                        reportId = selected.id,
                                    )
                                } else {
                                    ImageAttachmentPreview(
                                        bytes = state.attachmentBytes!!,
                                        filename = selected.originalFilename ?: "Medical image",
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }
        return
    }

    LazyColumn(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text(
                    text = strings.reportsTitle,
                    style = MaterialTheme.typography.headlineSmall,
                    modifier = Modifier.weight(1f),
                )
                OutlinedButton(
                    onClick = viewModel::refresh,
                    modifier = Modifier.height(48.dp),
                ) {
                    Text(strings.refreshButton)
                }
            }
        }

        if (state.isOfflineFallback) {
            item {
                Card(
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.tertiaryContainer,
                    ),
                ) {
                    Text(
                        text = strings.offlineBanner,
                        modifier = Modifier.padding(12.dp),
                    )
                }
            }
        } else if (!state.errorMessage.isNullOrBlank()) {
            item {
                Card(
                    colors = CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.errorContainer,
                    ),
                ) {
                    Text(
                        text = state.errorMessage!!,
                        color = MaterialTheme.colorScheme.onErrorContainer,
                        modifier = Modifier.padding(12.dp),
                    )
                }
            }
        }

        if (state.isLoading && state.reports.isEmpty()) {
            item { CircularProgressIndicator() }
        } else if (state.reports.isEmpty()) {
            item {
                Card(modifier = Modifier.fillMaxWidth()) {
                    Text(
                        text = strings.reportsEmpty,
                        modifier = Modifier.padding(16.dp),
                        style = MaterialTheme.typography.bodyLarge,
                    )
                }
            }
        } else {
            items(state.reports, key = { it.id }) { report ->
                Card(
                    modifier = Modifier
                        .fillMaxWidth()
                        .clickable { viewModel.selectReport(report) },
                ) {
                    Column(
                        modifier = Modifier.padding(16.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp),
                    ) {
                        Text(
                            text = report.title,
                            style = MaterialTheme.typography.titleMedium,
                        )
                        Text(
                            text = "${report.hospitalName} • ${report.fhirResourceType}",
                            style = MaterialTheme.typography.bodyMedium,
                        )
                        if (report.hasAttachment()) {
                            AssistChip(
                                onClick = { viewModel.selectReport(report) },
                                leadingIcon = {
                                    Icon(
                                        imageVector = Icons.Filled.AttachFile,
                                        contentDescription = null,
                                    )
                                },
                                label = {
                                    Text(report.originalFilename ?: "Attachment")
                                },
                            )
                        }
                        Text(
                            text = report.reportDate,
                            style = MaterialTheme.typography.bodySmall,
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun ImageAttachmentPreview(
    bytes: ByteArray,
    filename: String,
) {
    val imageBitmap = remember(bytes) {
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size)?.asImageBitmap()
    }
    if (imageBitmap == null) {
        Text(
            text = "Unable to decode image preview for $filename.",
            color = MaterialTheme.colorScheme.error,
            style = MaterialTheme.typography.bodyMedium,
        )
    } else {
        Image(
            bitmap = imageBitmap,
            contentDescription = filename,
            modifier = Modifier.fillMaxWidth(),
            contentScale = ContentScale.FillWidth,
        )
    }
}

@Composable
private fun PdfAttachmentPreview(
    bytes: ByteArray,
    reportId: String,
) {
    val context = LocalContext.current
    val pagesState by produceState<Result<List<ImageBitmap>>?>(
        initialValue = null,
        key1 = reportId,
        key2 = bytes.size,
    ) {
        value = withContext(Dispatchers.IO) {
            runCatching {
                val tmpFile = File(context.cacheDir, "report_$reportId.pdf")
                tmpFile.writeBytes(bytes)
                val bitmaps = mutableListOf<ImageBitmap>()
                try {
                    ParcelFileDescriptor.open(
                        tmpFile,
                        ParcelFileDescriptor.MODE_READ_ONLY,
                    ).use { pfd ->
                        PdfRenderer(pfd).use { renderer ->
                            val maxPages = renderer.pageCount.coerceAtMost(12)
                            for (index in 0 until maxPages) {
                                renderer.openPage(index).use { page ->
                                    val targetWidth = 1080
                                    val targetHeight = ((page.height.toFloat() / page.width.coerceAtLeast(1)) * targetWidth)
                                        .toInt()
                                        .coerceAtLeast(1)
                                    val bmp = Bitmap.createBitmap(
                                        targetWidth,
                                        targetHeight,
                                        Bitmap.Config.ARGB_8888,
                                    )
                                    Canvas(bmp).drawColor(Color.WHITE)
                                    page.render(
                                        bmp,
                                        null,
                                        null,
                                        PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY,
                                    )
                                    bitmaps.add(bmp.asImageBitmap())
                                }
                            }
                        }
                    }
                } finally {
                    tmpFile.delete()
                }
                bitmaps.toList()
            }
        }
    }

    when (val result = pagesState) {
        null -> Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            CircularProgressIndicator()
            Text("Rendering PDF pages...")
        }
        else -> result.onSuccess { pages ->
            if (pages.isEmpty()) {
                Text("PDF contains no renderable pages.")
            } else {
                Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    pages.forEachIndexed { idx, pageBitmap ->
                        Text(
                            text = "Page ${idx + 1} of ${pages.size}",
                            style = MaterialTheme.typography.labelMedium,
                            color = MaterialTheme.colorScheme.secondary,
                        )
                        Image(
                            bitmap = pageBitmap,
                            contentDescription = "PDF Page ${idx + 1}",
                            modifier = Modifier.fillMaxWidth(),
                            contentScale = ContentScale.FillWidth,
                        )
                    }
                }
            }
        }.onFailure { err ->
            Text(
                text = "Unable to render PDF: ${err.message ?: "Unknown error"}",
                color = MaterialTheme.colorScheme.error,
                style = MaterialTheme.typography.bodyMedium,
            )
        }
    }
}
