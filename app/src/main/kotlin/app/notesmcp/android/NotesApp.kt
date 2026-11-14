package app.notesmcp.android

import android.app.Application
import android.os.StrictMode
import app.notesmcp.android.di.AppContainer

class NotesApp : Application() {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        if (BuildConfig.DEBUG) {
            StrictMode.setThreadPolicy(StrictMode.ThreadPolicy.Builder().detectAll().penaltyLog().build())
        }
        container = AppContainer(this)
        container.start()
    }
}
