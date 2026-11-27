package app.notesmcp.android.ui.common

import androidx.compose.foundation.layout.padding
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.pluralStringResource
import app.notesmcp.android.R
import app.notesmcp.android.ui.designsystem.components.AppButton
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** The last row of a list the server pages: "Load more (240 left)". Disabled while a load is running. */
@Composable
fun LoadMoreRow(left: Int, loading: Boolean, onLoad: () -> Unit) {
    AppButton(
        pluralStringResource(R.plurals.load_more, left, left),
        onLoad,
        modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.md),
        enabled = !loading,
        fillWidth = true,
        loading = loading
    )
}
