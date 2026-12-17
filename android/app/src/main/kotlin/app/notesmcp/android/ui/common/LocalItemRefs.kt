package app.notesmcp.android.ui.common

import androidx.compose.runtime.staticCompositionLocalOf

/** The `#123`s a body may link: each to its item's id, as the server named them, and how to open one. */
class ItemRefLinks(val ids: Map<String, String>, val open: (itemId: String) -> Unit)

/** Null where item numbers are not followed; a number not in [ItemRefLinks.ids] stays plain text. */
val LocalItemRefs = staticCompositionLocalOf<ItemRefLinks?> { null }
