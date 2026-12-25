package app.notesmcp.android.ui.common

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.core.MutableTransitionState
import androidx.compose.animation.fadeIn
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import app.notesmcp.android.R
import app.notesmcp.android.core.result.AppError
import app.notesmcp.android.ui.designsystem.components.AppIcon
import app.notesmcp.android.ui.designsystem.components.AppText
import app.notesmcp.android.ui.designsystem.components.Banner
import app.notesmcp.android.ui.designsystem.components.BannerTone
import app.notesmcp.android.ui.designsystem.components.PullToRefreshBox
import app.notesmcp.android.ui.designsystem.components.TouchTarget
import app.notesmcp.android.ui.designsystem.components.asHeading
import app.notesmcp.android.ui.designsystem.components.listBottomPadding
import app.notesmcp.android.ui.designsystem.theme.AppTheme
import app.notesmcp.android.ui.designsystem.tokens.Motion
import app.notesmcp.android.ui.designsystem.tokens.Sizes
import app.notesmcp.android.ui.designsystem.tokens.Spacing

/** A 48 dp icon button for a page header (search, filter); [description] is what TalkBack reads. */
@Composable
fun HeaderIconButton(iconRes: Int, description: String, onClick: () -> Unit, modifier: Modifier = Modifier) {
    TouchTarget(onClick, modifier.semantics { contentDescription = description }) {
        Box(Modifier.padding(Spacing.sm), contentAlignment = Alignment.Center) {
            AppIcon(iconRes, tint = AppTheme.colors.ink2, size = Spacing.xl)
        }
    }
}

/** The title row of a screen; [onBack] adds a back arrow for screens opened from another screen. */
@Composable
fun PageHeader(
    title: String,
    modifier: Modifier = Modifier,
    onBack: (() -> Unit)? = null,
    subtitle: String? = null,
    end: (@Composable () -> Unit)? = null,
    /** A page whose content opens with its own 28 sp title (an item) gives its header word a smaller size. */
    titleStyle: TextStyle = AppTheme.type.pageTitle
) {
    val back = stringResource(R.string.a11y_back)
    Row(
        // Back sits in the margin; without it the title starts at the page margin, like the rows below it.
        modifier
            .fillMaxWidth()
            .padding(start = if (onBack != null) Spacing.sm else Spacing.lg, end = Spacing.lg, top = Spacing.lg),
        horizontalArrangement = Arrangement.spacedBy(Spacing.xs),
        verticalAlignment = Alignment.CenterVertically
    ) {
        if (onBack != null) {
            TouchTarget(onBack, Modifier.semantics { contentDescription = back }) {
                AppIcon(R.drawable.ic_chevron_left, tint = AppTheme.colors.ink, size = Spacing.xl)
            }
        }
        Column(Modifier.weight(1f)) {
            if (subtitle != null) AppText(subtitle, style = AppTheme.type.secondary, color = AppTheme.colors.ink3)
            AppText(title, Modifier.asHeading(), style = titleStyle, maxLines = 2)
        }
        end?.invoke()
        // Search is a header icon on top-level pages (it left the bottom bar); a page opened from another has Back.
        if (onBack == null) SearchIcon()
    }
}

/** The header's way into Search, drawn only where [LocalOpenSearch] is provided. */
@Composable
fun SearchIcon() {
    val open = LocalOpenSearch.current ?: return
    HeaderIconButton(R.drawable.ic_search, stringResource(R.string.nav_search), open)
}

/**
 * The frame every read-only screen shares: header, loading skeleton, error with Try again, pull to refresh,
 * an inline notice for refresh problems, the content, and the "Updated" footer. [above] sits under the header in
 * every state, for controls that must stay usable while a new answer loads or fails (a list's sort and filters).
 */
@Composable
fun <D> ResourceScreen(
    state: ResourceState<D>,
    title: String,
    onRefresh: () -> Unit,
    modifier: Modifier = Modifier,
    onBack: (() -> Unit)? = null,
    subtitle: ((D) -> String?)? = null,
    above: (@Composable () -> Unit)? = null,
    headerEnd: (@Composable () -> Unit)? = null,
    /** Wraps the loaded screen's header, as a selection bar drawn over it does. */
    headerFrame: (@Composable (@Composable () -> Unit) -> Unit)? = null,
    titleStyle: TextStyle = AppTheme.type.pageTitle,
    content: LazyListScope.(D) -> Unit
) {
    Box(modifier.fillMaxSize(), contentAlignment = Alignment.TopCenter) {
        Column(Modifier.widthIn(max = Sizes.contentMaxWidth).fillMaxSize()) {
            when (state) {
                ResourceState.Loading -> {
                    PageHeader(title, onBack = onBack, end = headerEnd, titleStyle = titleStyle)
                    above?.invoke()
                    LoadingRows(Modifier.padding(top = Spacing.lg))
                }
                is ResourceState.Error -> {
                    PageHeader(title, onBack = onBack, end = headerEnd, titleStyle = titleStyle)
                    above?.invoke()
                    ErrorState(state.error, onRefresh)
                }
                is ResourceState.Content -> FadeIn {
                    val heading = subtitle?.invoke(state.value)
                    val plain: @Composable () -> Unit = {
                        PageHeader(title, onBack = onBack, subtitle = heading, end = headerEnd, titleStyle = titleStyle)
                    }
                    val header: @Composable () -> Unit = { headerFrame?.invoke(plain) ?: plain() }
                    PullToRefreshBox(refreshing = state.refreshing, onRefresh = onRefresh) {
                        LazyColumn(
                            Modifier.fillMaxSize(),
                            contentPadding = PaddingValues(bottom = listBottomPadding())
                        ) {
                            resourceRows(state, header, onRefresh, above, content)
                        }
                    }
                }
            }
        }
    }
}

/** The rows of a loaded screen: header, refresh problem, [content], footer. Content keys never collide with these. */
internal fun <D> LazyListScope.resourceRows(
    state: ResourceState.Content<D>,
    header: @Composable () -> Unit,
    onRefresh: () -> Unit,
    above: (@Composable () -> Unit)? = null,
    content: LazyListScope.(D) -> Unit
) {
    item(key = "header", contentType = "header") { header() }
    above?.let { item(key = "above", contentType = "above") { it() } }
    refreshErrorBanner(state.refreshError, onRetry = onRefresh)
    content(state.value)
    item(key = "footer", contentType = "footer") { FreshnessFooter(state.freshness) }
}

/** A refresh that failed over rows already shown: the rows stay, this says why and offers Retry. */
fun LazyListScope.refreshErrorBanner(error: AppError?, key: String = "refresh-error", onRetry: () -> Unit) {
    if (error == null) return
    item(key = key, contentType = "banner") {
        Banner(
            message = error.message(),
            tone = BannerTone.ERROR,
            modifier = Modifier.padding(horizontal = Spacing.lg, vertical = Spacing.sm),
            actionLabel = stringResource(R.string.banner_action_retry),
            onAction = onRetry
        )
    }
}

/** Stateful wrapper: collects a [ResourceViewModel] and keeps it fresh while the screen is visible. */
@Composable
fun <D> ResourceRoute(
    viewModel: ResourceViewModel<D>,
    title: String,
    modifier: Modifier = Modifier,
    onBack: (() -> Unit)? = null,
    subtitle: ((D) -> String?)? = null,
    above: (@Composable () -> Unit)? = null,
    headerEnd: (@Composable () -> Unit)? = null,
    headerFrame: (@Composable (@Composable () -> Unit) -> Unit)? = null,
    titleStyle: TextStyle = AppTheme.type.pageTitle,
    /** What else the page shows and reads again on a pull or a Retry (a record's comments). */
    alsoRefresh: () -> Unit = {},
    content: LazyListScope.(D) -> Unit
) {
    val state by viewModel.state.collectAsStateWithLifecycle()
    WhileVisible(viewModel) { viewModel.keepFresh() }
    ResourceScreen(
        state,
        title,
        {
            viewModel.refreshNow()
            alsoRefresh()
        },
        modifier,
        onBack,
        subtitle,
        above,
        headerEnd,
        headerFrame,
        titleStyle,
        content
    )
}

/** Content eases in when it replaces the loading rows (opacity only, so it stays with animations removed). */
@Composable
private fun FadeIn(content: @Composable () -> Unit) {
    val visible = remember { MutableTransitionState(false).apply { targetState = true } }
    AnimatedVisibility(visibleState = visible, enter = fadeIn(Motion.feedback(Motion.BASE))) { content() }
}
