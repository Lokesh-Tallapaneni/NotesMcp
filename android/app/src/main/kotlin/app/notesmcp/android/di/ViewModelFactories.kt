package app.notesmcp.android.di

import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.createSavedStateHandle
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import app.notesmcp.android.core.connectivity.ConnectionState
import app.notesmcp.android.core.lock.BiometricGate
import app.notesmcp.android.data.repository.Resource
import app.notesmcp.android.domain.model.ItemAttachment
import app.notesmcp.android.domain.time.ServerDay
import app.notesmcp.android.ui.common.ResourceViewModel
import app.notesmcp.android.ui.feature.attachment.AttachmentViewModel
import app.notesmcp.android.ui.feature.connect.ConnectViewModel
import app.notesmcp.android.ui.feature.inbox.InboxActionsViewModel
import app.notesmcp.android.ui.feature.item.ItemActionsViewModel
import app.notesmcp.android.ui.feature.map.TreeViewModel
import app.notesmcp.android.ui.feature.projects.CatalogActionsViewModel
import app.notesmcp.android.ui.feature.queue.QueueViewModel
import app.notesmcp.android.ui.feature.quickadd.QuickAddViewModel
import app.notesmcp.android.ui.feature.records.RecordFormViewModel
import app.notesmcp.android.ui.feature.search.SearchViewModel
import app.notesmcp.android.ui.feature.settings.LocalSettingsViewModel
import app.notesmcp.android.ui.feature.settings.SettingsViewModel
import app.notesmcp.android.ui.feature.tasks.BatchActionsViewModel
import app.notesmcp.android.ui.feature.tasks.TasksViewModel
import app.notesmcp.android.ui.feature.today.TodayViewModel
import java.time.ZoneId
import kotlinx.coroutines.flow.map

/** One factory per screen, so a screen's view model never reaches into the container itself. */
fun AppContainer.connectFactory(initialAddress: String): ViewModelProvider.Factory = viewModelFactory {
    initializer { ConnectViewModel(sessionRepository, initialAddress) }
}

fun AppContainer.todayFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer { TodayViewModel(todayRepository, syncScheduler, clock) }
}

fun AppContainer.tasksFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        TasksViewModel(
            taskRepository,
            syncScheduler,
            clock,
            serverTimezone = { sessionRepository.account.value?.serverTimezone },
            savedState = createSavedStateHandle(),
            myName = people.me().observe().map { it?.value.orEmpty() }
        )
    }
}

fun AppContainer.settingsFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        SettingsViewModel(
            sessionRepository,
            signOut,
            deviceTimezone = { ZoneId.systemDefault().id },
            pendingCount = outboxRepository.openCount
        )
    }
}

private const val DEFAULT_INTERVAL_MS = 300_000L

/** A factory for any read-only screen: the saved answer first, refreshed while visible. */
fun <D> AppContainer.resourceFactory(
    resource: Resource<D>,
    intervalMs: Long = DEFAULT_INTERVAL_MS
): ViewModelProvider.Factory = viewModelFactory {
    initializer { ResourceViewModel(resource, syncScheduler, clock, intervalMs) }
}

fun AppContainer.searchFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer { SearchViewModel(searchRepository) }
}

/** Search as a screen: it also keeps recent searches on this phone. */
fun AppContainer.searchScreenFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer { SearchViewModel(searchRepository, settings.recentSearches, settings::setRecentSearches) }
}

/** The viewer for one attachment: cached copy or download, previews read on the default dispatcher. */
fun AppContainer.attachmentFactory(attachment: ItemAttachment): ViewModelProvider.Factory = viewModelFactory {
    initializer { AttachmentViewModel(attachment, attachmentFiles::get, dispatchers.default) }
}

fun AppContainer.recordFormFactory(projectId: String, typeName: String, recordId: String?): ViewModelProvider.Factory =
    viewModelFactory {
        initializer { RecordFormViewModel(recordsModule.editor, projectId, typeName, recordId, records::detail) }
    }

fun AppContainer.queueFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer { QueueViewModel(outboxRepository) }
}

fun AppContainer.quickAddFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        QuickAddViewModel(
            outbox = outboxRepository,
            today = { ServerDay.today(clock.now(), sessionRepository.account.value?.serverTimezone) },
            zone = { ZoneId.systemDefault() },
            savedState = createSavedStateHandle(),
            online = connectivity.state.map { it == ConnectionState.ONLINE }
        )
    }
}

fun AppContainer.itemActionsFactory(itemId: String): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        val pins = readRepository.pins()
        ItemActionsViewModel(
            itemId = itemId,
            editor = itemEditor,
            canWrite = sessionRepository.account.map { it?.canWrite == true },
            online = connectivity.state.map { it == ConnectionState.ONLINE },
            pinned = pins.observe().map { it?.value?.contains(itemId) == true },
            source = readRepository.item(itemId).observe().map { it?.value?.source },
            refreshPins = { pins.refresh() }
        )
    }
}

fun AppContainer.inboxActionsFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        InboxActionsViewModel(
            reviewer = changeReviewer,
            canWrite = sessionRepository.account.map { it?.canWrite == true },
            online = connectivity.state.map { it == ConnectionState.ONLINE },
            ownLabel = sessionRepository.account.map { it?.displayName }
        )
    }
}

fun AppContainer.batchActionsFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        BatchActionsViewModel(
            batch = batchEditor,
            canWrite = sessionRepository.account.map { it?.canWrite == true },
            online = connectivity.state.map { it == ConnectionState.ONLINE }
        )
    }
}

fun AppContainer.catalogActionsFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        CatalogActionsViewModel(
            editor = catalogEditor,
            canWrite = sessionRepository.account.map { it?.canWrite == true },
            online = connectivity.state.map { it == ConnectionState.ONLINE },
            canAdmin = sessionRepository.account.map { it?.canAdmin == true }
        )
    }
}

fun AppContainer.localSettingsFactory(context: android.content.Context): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        LocalSettingsViewModel(
            settings = settings,
            appLock = appLock,
            applyReminders = reminderScheduler::apply,
            canAuthenticate = { BiometricGate.canAuthenticate(context) }
        )
    }
}

/** The Tree a level at a time, from `/tree`. */
fun AppContainer.treeFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer { TreeViewModel(trees, clock) }
}
