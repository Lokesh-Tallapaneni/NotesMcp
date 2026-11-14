package app.notesmcp.android.data.local

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase

private const val DATABASE_NAME = "notesmcp.db"

/** Version 2 adds the snapshot cache for the read-only screens. Nothing existing changes. */
val MIGRATION_1_2 = object : Migration(1, 2) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE IF NOT EXISTS `snapshots` (`cacheKey` TEXT NOT NULL, `json` TEXT NOT NULL, " +
                "`fetchedAt` INTEGER NOT NULL, PRIMARY KEY(`cacheKey`))"
        )
    }
}

@Database(
    entities = [
        ItemEntity::class,
        ItemStatusEntity::class,
        ItemTagEntity::class,
        ScopeMemberEntity::class,
        NavCountsEntity::class,
        SyncStateEntity::class,
        SnapshotEntity::class
    ],
    version = 2,
    exportSchema = true
)
abstract class AppDatabase : RoomDatabase() {
    abstract fun itemDao(): ItemDao

    abstract fun navCountsDao(): NavCountsDao

    abstract fun syncStateDao(): SyncStateDao

    abstract fun snapshotDao(): SnapshotDao

    companion object {
        fun open(context: Context): AppDatabase =
            Room.databaseBuilder(context, AppDatabase::class.java, DATABASE_NAME)
                .addMigrations(MIGRATION_1_2)
                .build()
    }
}
