package app.notesmcp.android.di

import androidx.lifecycle.ViewModelProvider
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import app.notesmcp.android.ui.feature.connect.ConnectViewModel
import app.notesmcp.android.ui.feature.settings.SettingsViewModel
import app.notesmcp.android.ui.feature.tasks.TasksViewModel
import app.notesmcp.android.ui.feature.today.TodayViewModel
import java.time.ZoneId

/** One factory per screen, so a screen's view model never reaches into the container itself. */
fun AppContainer.connectFactory(initialAddress: String): ViewModelProvider.Factory = viewModelFactory {
    initializer { ConnectViewModel(sessionRepository, initialAddress) }
}

fun AppContainer.todayFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer { TodayViewModel(todayRepository, syncScheduler, clock) }
}

fun AppContainer.tasksFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer {
        TasksViewModel(taskRepository, syncScheduler, clock, serverTimezone = {
            sessionRepository.account.value?.serverTimezone
        })
    }
}

fun AppContainer.settingsFactory(): ViewModelProvider.Factory = viewModelFactory {
    initializer { SettingsViewModel(sessionRepository, signOut, deviceTimezone = { ZoneId.systemDefault().id }) }
}
