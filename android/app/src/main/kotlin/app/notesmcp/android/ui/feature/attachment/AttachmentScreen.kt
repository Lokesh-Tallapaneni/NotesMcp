package app.notesmcp.android.ui.feature.attachment

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.pdf.PdfRenderer
import android.os.ParcelFileDescriptor
import android.widget.Toast
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.LazyListState
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.core.content.FileProvider
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.domain.attachment.AttachmentKind
import app.notesmcp.android.domain.attachment.AttachmentKinds
import app.notesmcp.android.ui.common.ErrorState
import app.notesmcp.android.ui.common.LoadingRows
import app.notesmcp.android.ui.common.MarkdownBlockView
import app.notesmcp.android.ui.common.MutedText
import app.notesmcp.android.ui.common.PageHeader
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.ProgressBar
import app.notesmcp.android.ui.designsystem.components.listContentPadding
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Radii
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import java.io.File
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext

/** Stateful wrapper: the attachment's state, and Open with / Share through the app's FileProvider. */
@Composable
fun AttachmentRoute(viewModel: AttachmentViewModel, work: CoroutineDispatcher, onBack: () -> Unit) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    val mime = viewModel.attachment.mimeType.ifBlank { "application/octet-stream" }
    AttachmentScreen(
        name = viewModel.attachment.name,
        kind = viewModel.kind,
        state = state,
        onBack = onBack,
        onRetry = viewModel::retry,
        onOpenWith = { file -> handOver(context, file, mime, Intent.ACTION_VIEW) },
        onShare = { file -> handOver(context, file, mime, Intent.ACTION_SEND) },
        work = work
    )
}

/** The viewer, stateless: header, Open with and Share once the file is here, then the preview for its kind. */
@Composable
fun AttachmentScreen(
    name: String,
    kind: AttachmentKind,
    state: AttachmentUiState,
    onBack: () -> Unit,
    onRetry: () -> Unit,
    onOpenWith: (File) -> Unit,
    onShare: (File) -> Unit,
    work: CoroutineDispatcher? = null
) {
    // Held here, composed in every state, so the page read survives a rotation while the file is opened again.
    val pdfList = rememberLazyListState()
    Box(Modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = Sizes.contentMaxWidth).fillMaxSize()) {
            PageHeader(name, onBack = onBack)
            when (state) {
                is AttachmentUiState.Downloading -> Downloading(state.fraction)
                is AttachmentUiState.Failed -> ErrorState(state.error, onRetry)
                is AttachmentUiState.Ready -> {
                    Actions(state.file, onOpenWith, onShare)
                    Preview(kind, state, work, pdfList)
                }
            }
        }
    }
}

@Composable
private fun Downloading(fraction: Float?) {
    val label = stringResource(R.string.attachment_downloading)
    Column(
        Modifier.fillMaxWidth().padding(Spacing.lg).semantics { contentDescription = label },
        verticalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        AppText(label, color = AppTheme.colors.ink2)
        ProgressBar(fraction ?: 0f)
    }
}

@Composable
private fun Actions(file: File, onOpenWith: (File) -> Unit, onShare: (File) -> Unit) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = Spacing.lg, vertical = Spacing.sm),
        horizontalArrangement = Arrangement.spacedBy(Spacing.sm)
    ) {
        AppButton(stringResource(R.string.attachment_open_with), { onOpenWith(file) })
        AppButton(stringResource(R.string.attachment_share), { onShare(file) })
    }
}

@Composable
private fun Preview(
    kind: AttachmentKind,
    state: AttachmentUiState.Ready,
    work: CoroutineDispatcher?,
    pdfList: LazyListState
) {
    when (val preview = state.preview) {
        is AttachmentPreview.Image -> ZoomableImage(preview.bitmap)
        is AttachmentPreview.Pdf -> if (work !=
            null
        ) {
            PdfPages(preview.file, work, pdfList)
        } else {
            Card(kind, unreadable = false)
        }
        is AttachmentPreview.Text -> LazyColumn(Modifier.fillMaxSize(), contentPadding = listContentPadding()) {
            textRows(preview)
        }
        is AttachmentPreview.Markdown -> LazyColumn(Modifier.fillMaxSize(), contentPadding = listContentPadding()) {
            if (preview.truncated) item(key = "cut") { MutedText(stringResource(R.string.attachment_text_cut)) }
            items(preview.blocks.size, key = { "block:$it" }) { MarkdownBlockView(preview.blocks[it], null) }
        }
        is AttachmentPreview.Card -> Card(kind, preview.unreadable)
    }
}

private fun LazyListScope.textRows(preview: AttachmentPreview.Text) {
    if (preview.markup) {
        item(key = "markup") {
            Banner(
                stringResource(R.string.attachment_markup_as_text),
                Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
                tone = BannerTone.WARNING
            )
        }
    }
    if (preview.truncated) item(key = "cut") { MutedText(stringResource(R.string.attachment_text_cut)) }
    val chunks = preview.lines.chunked(LINES_PER_ROW)
    items(chunks.size, key = { "lines:$it" }) { index ->
        AppText(
            chunks[index].joinToString("\n"),
            Modifier.padding(horizontal = Spacing.lg),
            style = AppTheme.type.mono
        )
    }
}

@Composable
private fun Card(kind: AttachmentKind, unreadable: Boolean) {
    Column(Modifier.fillMaxWidth().padding(Spacing.lg), verticalArrangement = Arrangement.spacedBy(Spacing.sm)) {
        AppText(
            stringResource(if (unreadable) R.string.attachment_unreadable_preview else R.string.attachment_no_preview),
            color = AppTheme.colors.ink2
        )
        if (kind == AttachmentKind.OTHER) MutedText(stringResource(R.string.attachment_open_with_hint))
    }
}

/** Pinch to zoom (1x to 5x) and drag to pan; the bitmap is already downsampled to the side limit. */
@Composable
private fun ZoomableImage(bitmap: Bitmap) {
    var scale by remember { mutableFloatStateOf(1f) }
    var offset by remember { mutableStateOf(Offset.Zero) }
    val image = remember(bitmap) { bitmap.asImageBitmap() }
    val description = stringResource(R.string.attachment_image_description)
    Image(
        bitmap = image,
        contentDescription = description,
        modifier = Modifier
            .fillMaxSize()
            .pointerInput(Unit) {
                detectTransformGestures { _, pan, zoom, _ ->
                    scale = (scale * zoom).coerceIn(1f, MAX_ZOOM)
                    offset = if (scale == 1f) Offset.Zero else offset + pan
                }
            }
            .graphicsLayer(scaleX = scale, scaleY = scale, translationX = offset.x, translationY = offset.y)
    )
}

/** Each page is rendered on [work] at screen width when it scrolls into view, one page at a time. */
@Composable
private fun PdfPages(file: File, work: CoroutineDispatcher, list: LazyListState) {
    // Opened on [work]: reading every page's shape must not hold up the first frame.
    var opened by remember { mutableStateOf<PdfOpening>(PdfOpening.Opening) }
    LaunchedEffect(file) {
        val opening = withContext(work) { OpenPdf.open(file) }
        opened = if (opening != null) PdfOpening.Ready(opening) else PdfOpening.Unreadable
    }
    val pdf = (opened as? PdfOpening.Ready)?.pdf
    DisposableEffect(pdf) { onDispose { pdf?.close() } }
    if (pdf == null) {
        if (opened == PdfOpening.Unreadable) Card(AttachmentKind.PDF, unreadable = true) else LoadingRows()
        return
    }
    val widthPx = with(LocalDensity.current) { LocalConfiguration.current.screenWidthDp * density }.toInt()
    Box(Modifier.fillMaxSize()) {
        LazyColumn(
            Modifier.fillMaxSize(),
            state = list,
            contentPadding = listContentPadding(),
            verticalArrangement = Arrangement.spacedBy(Spacing.sm)
        ) {
            items(pdf.pageCount, key = { "page:$it" }) { index ->
                // Keyed on the width too: after a rotation each page is drawn again at the new width, not stretched.
                var page by remember(pdf, index, widthPx) { mutableStateOf<Bitmap?>(null) }
                LaunchedEffect(pdf, index, widthPx) { page = withContext(work) { pdf.render(index, widthPx) } }
                val label = stringResource(R.string.attachment_pdf_page, index + 1, pdf.pageCount)
                Box(Modifier.fillMaxWidth().aspectRatio(pdf.ratio(index)).semantics { contentDescription = label }) {
                    page?.let {
                        Image(it.asImageBitmap(), contentDescription = null, modifier = Modifier.fillMaxSize())
                    }
                }
            }
        }
        // Which page is on screen, always visible; the pages themselves also say it to screen readers.
        val shown by remember { derivedStateOf { list.firstVisibleItemIndex + 1 } }
        AppText(
            stringResource(R.string.attachment_pdf_page, shown, pdf.pageCount),
            Modifier.align(Alignment.BottomCenter).padding(Spacing.md).clip(Radii.full)
                .background(AppTheme.colors.ink).padding(horizontal = Spacing.md, vertical = Spacing.xs)
                .clearAndSetSemantics { },
            style = AppTheme.type.caption,
            color = AppTheme.colors.onInk
        )
    }
}

private sealed interface PdfOpening {
    data object Opening : PdfOpening

    data object Unreadable : PdfOpening

    data class Ready(val pdf: OpenPdf) : PdfOpening
}

/** A PdfRenderer behind a lock (it allows one open page at a time) that caps each page's bitmap size. */
private class OpenPdf private constructor(private val renderer: PdfRenderer) {
    private val lock = Mutex()

    @Volatile private var closing = false

    @Volatile private var closed = false
    private val ratios = (0 until renderer.pageCount).map { i ->
        renderer.openPage(i).use { it.width.toFloat() / it.height.coerceAtLeast(1) }
    }
    val pageCount: Int get() = renderer.pageCount

    fun ratio(index: Int): Float = ratios[index].coerceIn(MIN_RATIO, MAX_RATIO)

    suspend fun render(index: Int, widthPx: Int): Bitmap = lock.withLock {
        if (closing) throw CancellationException("the viewer was closed")
        try {
            renderer.openPage(index).use { page ->
                val width = widthPx.coerceIn(1, AttachmentKinds.IMAGE_MAX_SIDE)
                val height = (width / ratio(index)).toInt().coerceIn(1, AttachmentKinds.IMAGE_MAX_SIDE * 2)
                Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888).also {
                    it.eraseColor(android.graphics.Color.WHITE)
                    page.render(it, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                }
            }
        } finally {
            closeIfRequested()
        }
    }

    /** Closes now, or right after the page being drawn: a renderer must not close under an open page. */
    fun close() {
        closing = true
        if (lock.tryLock()) {
            try {
                closeIfRequested()
            } finally {
                lock.unlock()
            }
        }
    }

    private fun closeIfRequested() {
        if (closing && !closed) {
            closed = true
            renderer.close()
        }
    }

    companion object {
        fun open(file: File): OpenPdf? = try {
            OpenPdf(PdfRenderer(ParcelFileDescriptor.open(file, ParcelFileDescriptor.MODE_READ_ONLY)))
        } catch (_: java.io.IOException) {
            null
        } catch (_: SecurityException) {
            null
        }
    }
}

/** Hands [file] to another app read-only, through a content:// grant; never a file:// path. */
private fun handOver(context: Context, file: File, mime: String, action: String) {
    val uri = FileProvider.getUriForFile(context, context.packageName + PROVIDER_SUFFIX, file)
    val intent = Intent(action).apply {
        if (action == Intent.ACTION_SEND) {
            type = mime
            putExtra(Intent.EXTRA_STREAM, uri)
        } else {
            setDataAndType(uri, mime)
        }
        addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }
    try {
        context.startActivity(Intent.createChooser(intent, null))
    } catch (_: ActivityNotFoundException) {
        Toast.makeText(context, R.string.attachment_no_app, Toast.LENGTH_LONG).show()
    }
}

private const val PROVIDER_SUFFIX = ".files"
private const val LINES_PER_ROW = 40
private const val MAX_ZOOM = 5f
private const val MIN_RATIO = 0.2f
private const val MAX_RATIO = 5f
