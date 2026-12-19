package app.notesmcp.android.data.local

import androidx.room.testing.MigrationTestHelper
import androidx.sqlite.db.framework.FrameworkSQLiteOpenHelperFactory
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class MigrationTest {
    @get:Rule
    val helper = MigrationTestHelper(
        InstrumentationRegistry.getInstrumentation(),
        AppDatabase::class.java,
        emptyList(),
        FrameworkSQLiteOpenHelperFactory()
    )

    @Test
    fun migratingFromOneToTwoKeepsDataAndAddsSnapshots() {
        helper.createDatabase(TEST_DB, 1).use { db ->
            db.execSQL(
                "INSERT INTO nav_counts (id, inbox, tasks, notes, today, sourcesAttention) VALUES (0, 1, 2, 3, 4, 0)"
            )
            db.execSQL(
                "INSERT INTO items (id, title, isTask, done, source, updatedAt, pending, syncedAt) " +
                    "VALUES ('a', 'Kept', 1, 0, 'local', 'x', 0, 1)"
            )
        }
        helper.runMigrationsAndValidate(TEST_DB, 2, true, MIGRATION_1_2).use { db ->
            db.query("SELECT title FROM items WHERE id = 'a'").use {
                it.moveToFirst()
                assertEquals("Kept", it.getString(0))
            }
            db.query("SELECT tasks FROM nav_counts WHERE id = 0").use {
                it.moveToFirst()
                assertEquals(2, it.getInt(0))
            }
            db.execSQL("INSERT INTO snapshots (cacheKey, json, fetchedAt) VALUES ('notes', '{}', 1)")
            db.query("SELECT COUNT(*) FROM snapshots").use {
                it.moveToFirst()
                assertEquals(1, it.getInt(0))
            }
        }
    }

    @Test
    fun migratingFromTwoToThreeKeepsItemsAndAddsAnEmptyOutboxThatTakesActions() {
        helper.createDatabase(TEST_DB, 2).use { db ->
            db.execSQL(
                "INSERT INTO items (id, title, isTask, done, source, updatedAt, pending, syncedAt) " +
                    "VALUES ('a', 'Kept', 1, 0, 'local', 'x', 0, 1)"
            )
        }
        helper.runMigrationsAndValidate(TEST_DB, 3, true, MIGRATION_2_3).use { db ->
            db.query("SELECT title FROM items WHERE id = 'a'").use {
                it.moveToFirst()
                assertEquals("Kept", it.getString(0))
            }
            db.query("SELECT COUNT(*) FROM outbox").use {
                it.moveToFirst()
                assertEquals(0, it.getInt(0))
            }
            db.execSQL(QUEUED_ACTION)
            db.query("SELECT payload FROM outbox").use {
                it.moveToFirst()
                assertEquals(PAYLOAD, it.getString(0))
            }
        }
    }

    @Test
    fun migratingFromNineToTenKeepsItemsWithNoShortIdYet() {
        helper.createDatabase(TEST_DB, 9).use { db ->
            db.execSQL(
                "INSERT INTO items (id, title, isTask, done, source, updatedAt, pending, syncedAt, assignedToMe) " +
                    "VALUES ('a', 'Kept', 1, 0, 'local', 'x', 0, 1, 0)"
            )
        }
        helper.runMigrationsAndValidate(TEST_DB, 10, true, MIGRATION_9_10).use { db ->
            db.query("SELECT title, ref FROM items WHERE id = 'a'").use {
                it.moveToFirst()
                assertEquals("Kept", it.getString(0))
                assertTrue(it.isNull(1))
            }
        }
    }

    @Test
    fun theWholeChainFromOneKeepsItemsAndFromThreeKeepsUnsentActions() {
        helper.createDatabase(TEST_DB, 1).use { db ->
            db.execSQL(
                "INSERT INTO items (id, title, isTask, done, source, updatedAt, pending, syncedAt) " +
                    "VALUES ('a', 'Kept', 1, 0, 'local', 'x', 0, 1)"
            )
        }
        helper.runMigrationsAndValidate(TEST_DB, 3, true, MIGRATION_1_2, MIGRATION_2_3).use { db ->
            db.execSQL(QUEUED_ACTION)
        }
        helper.runMigrationsAndValidate(TEST_DB, LATEST, true, *ALL_MIGRATIONS.toTypedArray()).use { db ->
            db.query("SELECT title FROM items WHERE id = 'a'").use {
                it.moveToFirst()
                assertEquals("Kept", it.getString(0))
            }
            db.query("SELECT type, payload, state, localRef FROM outbox").use {
                assertEquals(1, it.count)
                it.moveToFirst()
                assertEquals(listOf("ITEM", PAYLOAD, "PENDING", "local:1"), (0..3).map(it::getString))
            }
        }
    }

    @Test
    fun migratingFromThreeToFourKeepsItemsAndDefaultsAssignedToMeToFalse() {
        helper.createDatabase(TEST_DB, 3).use { db ->
            db.execSQL(
                "INSERT INTO items (id, title, isTask, done, source, updatedAt, pending, syncedAt) " +
                    "VALUES ('a', 'Kept', 1, 0, 'local', 'x', 0, 1)"
            )
        }
        helper.runMigrationsAndValidate(TEST_DB, 4, true, MIGRATION_3_4).use { db ->
            db.query("SELECT title, assignedToMe FROM items WHERE id = 'a'").use {
                it.moveToFirst()
                assertEquals("Kept", it.getString(0))
                assertEquals(0, it.getInt(1))
            }
        }
    }

    @Test
    fun migratingFromFourToFiveKeepsItemsAndLeavesNobodyAssigned() {
        helper.createDatabase(TEST_DB, 4).use { db ->
            db.execSQL(
                "INSERT INTO items (id, title, isTask, done, source, updatedAt, pending, syncedAt, assignedToMe) " +
                    "VALUES ('a', 'Kept', 1, 0, 'local', 'x', 0, 1, 1)"
            )
        }
        helper.runMigrationsAndValidate(TEST_DB, 5, true, MIGRATION_4_5).use { db ->
            db.query("SELECT title, assignedToMe, assignee FROM items WHERE id = 'a'").use {
                it.moveToFirst()
                assertEquals("Kept", it.getString(0))
                assertEquals(1, it.getInt(1))
                assertTrue(it.isNull(2))
            }
        }
    }

    @Test
    fun migratingFromFiveToSixKeepsNavCountsAndStartsWithNothingToReview() {
        helper.createDatabase(TEST_DB, 5).use { db ->
            db.execSQL(
                "INSERT INTO nav_counts (id, inbox, tasks, notes, today, sourcesAttention) VALUES (0, 3, 4, 5, 6, 0)"
            )
        }
        helper.runMigrationsAndValidate(TEST_DB, 6, true, MIGRATION_5_6).use { db ->
            db.query("SELECT inbox, review FROM nav_counts WHERE id = 0").use {
                it.moveToFirst()
                assertEquals(3, it.getInt(0))
                assertEquals(0, it.getInt(1))
            }
        }
    }

    @Test
    fun migratingFromSixToSevenKeepsNavCountsAndStartsWithNothingToApprove() {
        helper.createDatabase(TEST_DB, 6).use { db ->
            db.execSQL(
                "INSERT INTO nav_counts (id, inbox, tasks, notes, today, sourcesAttention, review) " +
                    "VALUES (0, 3, 4, 5, 6, 0, 2)"
            )
        }
        helper.runMigrationsAndValidate(TEST_DB, 7, true, MIGRATION_6_7).use { db ->
            db.query("SELECT review, agents FROM nav_counts WHERE id = 0").use {
                it.moveToFirst()
                assertEquals(2, it.getInt(0))
                assertEquals(0, it.getInt(1))
            }
        }
    }

    @Test
    fun migratingFromSevenToEightKeepsNavCountsAndLeavesPagesInUseUnknown() {
        helper.createDatabase(TEST_DB, 7).use { db ->
            db.execSQL(
                "INSERT INTO nav_counts (id, inbox, tasks, notes, today, sourcesAttention, review, agents) " +
                    "VALUES (0, 3, 4, 5, 6, 0, 2, 1)"
            )
        }
        helper.runMigrationsAndValidate(TEST_DB, 8, true, MIGRATION_7_8).use { db ->
            db.query("SELECT agents, pagesInUse FROM nav_counts WHERE id = 0").use {
                it.moveToFirst()
                assertEquals(1, it.getInt(0))
                assertTrue(it.isNull(1))
            }
        }
    }

    @Test
    fun migratingFromEightToNineKeepsNavCountsWithNoProjectsYet() {
        helper.createDatabase(TEST_DB, 8).use { db ->
            db.execSQL(
                "INSERT INTO nav_counts " +
                    "(id, inbox, tasks, notes, today, sourcesAttention, review, agents, pagesInUse) " +
                    "VALUES (0, 3, 4, 5, 6, 0, 2, 1, 'review')"
            )
        }
        helper.runMigrationsAndValidate(TEST_DB, 9, true, MIGRATION_8_9).use { db ->
            db.query("SELECT pagesInUse, projects FROM nav_counts WHERE id = 0").use {
                it.moveToFirst()
                assertEquals("review", it.getString(0))
                assertTrue(it.isNull(1))
            }
        }
    }

    private companion object {
        const val TEST_DB = "migration-test"
        const val LATEST = 10
        const val PAYLOAD = """{"title":"Buy milk"}"""
        const val QUEUED_ACTION =
            "INSERT INTO outbox (type, payload, idempotencyKey, state, attempts, localRef, followUps, createdAt) " +
                "VALUES ('ITEM', '$PAYLOAD', 'k1', 'PENDING', 0, 'local:1', '[]', 1)"
    }
}
