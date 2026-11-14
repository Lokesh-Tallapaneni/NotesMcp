package app.notesmcp.android.data.local

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase

private const val DATABASE_NAME = "notesmcp.db"

@Database(
    entities = [
        ItemEntity::class,
        ItemStatusEntity::class,
        ItemTagEntity::class,
        ScopeMemberEntity::class,
        NavCountsEntity::class,
        SyncStateEntity::class
    ],
    version = 1,
    exportSchema = true
)
abstract class AppDatabase : RoomDatabase() {
    abstract fun itemDao(): ItemDao

    abstract fun navCountsDao(): NavCountsDao

    abstract fun syncStateDao(): SyncStateDao

    companion object {
        fun open(context: Context): AppDatabase =
            Room.databaseBuilder(context, AppDatabase::class.java, DATABASE_NAME).build()
    }
}
