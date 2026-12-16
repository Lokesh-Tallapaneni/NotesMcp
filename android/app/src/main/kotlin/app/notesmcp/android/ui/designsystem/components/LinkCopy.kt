package app.notesmcp.android.ui.designsystem.components

import android.os.Build
import android.widget.Toast
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.PointerEventPass
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.platform.LocalViewConfiguration
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.TextLayoutResult
import app.notesmcp.android.R
import kotlinx.coroutines.withTimeoutOrNull

/** The web, mail or phone address of the link at [offset], or null when no link is there or it opens inside the app. */
fun AnnotatedString.linkAddressAt(offset: Int): String? {
    if (offset !in 0 until length) return null
    return getLinkAnnotations(offset, offset + 1).firstNotNullOfOrNull { (it.item as? LinkAnnotation.Url)?.url }
}

/**
 * Holding a link copies its address and gives a short buzz; letting go afterwards does not open it. The press is
 * watched before the text sees it ([PointerEventPass.Initial]) so the link's own tap still works for a quick touch.
 * Text without a link is left untouched.
 */
@Composable
fun Modifier.copyLinkOnLongPress(text: AnnotatedString, layout: () -> TextLayoutResult?): Modifier {
    if (!text.hasLinkAnnotations(0, text.length)) return this
    val copy = rememberCopyText()
    val haptic = LocalHapticFeedback.current
    val config = LocalViewConfiguration.current
    val copiedMessage = stringResource(R.string.link_copied)
    return pointerInput(text) {
        awaitEachGesture {
            val down = awaitFirstDown(requireUnconsumed = false, pass = PointerEventPass.Initial)
            val address = layout()?.let { linkUnder(text, it, down.position) } ?: return@awaitEachGesture
            val held = withTimeoutOrNull(config.longPressTimeoutMillis) {
                while (true) {
                    val change = awaitPointerEvent(PointerEventPass.Initial).changes.firstOrNull { it.id == down.id }
                    if (change == null ||
                        !change.pressed ||
                        (change.position - down.position).getDistance() > config.touchSlop
                    ) {
                        return@withTimeoutOrNull
                    }
                }
            } == null
            if (!held) return@awaitEachGesture
            copy(address, copiedMessage)
            haptic.performHapticFeedback(HapticFeedbackType.LongPress)
            do {
                val event = awaitPointerEvent(PointerEventPass.Initial)
                event.changes.forEach { it.consume() }
            } while (event.changes.any { it.pressed })
        }
    }
}

private fun linkUnder(text: AnnotatedString, layout: TextLayoutResult, position: Offset): String? {
    val offset = layout.getOffsetForPosition(position)
    // The layout answers with the nearest character; only a touch that lands on the text itself counts.
    return text.linkAddressAt(offset)?.takeIf { layout.getBoundingBox(offset).contains(position) }
}

/** Copies text and says so in [said]; Android 13+ shows its own "copied" chip, earlier versions a short note. */
@Composable
fun rememberCopyText(): (text: String, said: String) -> Unit {
    val clipboard = LocalClipboardManager.current
    val context = LocalContext.current
    return remember(clipboard, context) {
        { text, said ->
            clipboard.setText(AnnotatedString(text))
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
                Toast.makeText(context, said, Toast.LENGTH_SHORT).show()
            }
        }
    }
}
