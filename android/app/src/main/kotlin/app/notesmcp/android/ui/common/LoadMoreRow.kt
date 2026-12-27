package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import androidx.compose.ui.res.stringResource
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.core.result.AppResult
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Spacing
import kotlinx.coroutines.launch

/** The last row of a list the server pages: "Load more (240 left)". Disabled while a load is running. */
@Composable
fun LoadMoreRow(
    left: Int,
    loading: Boolean,
    label: String = pluralStringResource(R.plurals.load_more, left, left),
    onLoad: () -> Unit
) {
    AppButton(
        label,
        onLoad,
        modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.md),
        enabled = !loading,
        fillWidth = true,
        loading = loading
    )
}

/**
 * [LoadMoreRow] that runs [onLoad] itself: it spins while the page is read, and when the read fails it says why above
 * the button, which then tries again, so a tap never seems to do nothing.
 */
@Composable
fun LoadMoreRow(
    left: Int,
    label: String = pluralStringResource(R.plurals.load_more, left, left),
    onLoad: suspend () -> AppResult<Unit>
) {
    val scope = rememberCoroutineScope()
    var loading by remember { mutableStateOf(false) }
    var failed by remember { mutableStateOf<AppError?>(null) }
    Column {
        failed?.let { error ->
            AppText(
                stringResource(R.string.load_more_failed, error.message()),
                Modifier.padding(start = Spacing.lg, end = Spacing.lg, top = Spacing.md),
                style = AppTheme.type.secondary,
                color = AppTheme.colors.signal
            )
        }
        LoadMoreRow(left, loading, label) {
            scope.launch {
                loading = true
                try {
                    failed = (onLoad() as? AppResult.Failure)?.error
                } finally {
                    loading = false
                }
            }
        }
    }
}
