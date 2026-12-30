# The phone app

This page connects the NotesMCP phone app (Android) to your server. The app shows the same Today, Inbox, Tasks, Notes, projects and agent chats as the web dashboard, keeps a copy on the phone so you can read and change items offline, and sends your changes when it has a connection again.

## Before you start

- **An Android phone** running Android 8.0 or newer.
- **A server the phone can reach.** A NotesMCP that listens only on this computer (the default **This computer only**) cannot be reached from a phone. In **Settings › Network**, choose **My home network** to connect over your Wi-Fi, or **The internet** to connect from anywhere over HTTPS, then restart NotesMCP if Settings asks you to. See [First run](first-run.md#decide-who-can-reach-notesmcp).
- **The app installed.** The app's source is in the `android/` folder of the repository. See [Build and install the app](#build-and-install-the-app) below.

## Connect with the QR code

This is the simplest way, and it works without a password.

1. On the web, open **Settings › Phone**.
2. Optional: tick **Let this phone run agents** if you want to use your agents from the phone. This gives the phone an admin key. The app then always asks for your screen lock, or an app PIN. Leave it off otherwise.
3. Select **Show QR code**. Settings shows the code and the address the phone will connect to. That is the address you opened Settings at or, on `localhost`, this computer's address on your network; to use another, such as a Tailscale address, open Settings there first.
4. In the app, open **Connect**, tap **Scan QR code**, and point the camera at the code.

The app checks four things in turn: **Server answers**, **Key accepted**, **Who the key is** and **Key type checked**. When all pass, it opens your lists, and Settings › Phone says the phone is connected.

Making the code makes a key for the phone, shown only in that code. The key is a person key: the phone's changes apply directly and count as yours, without Review. **Settings › Phone** lists the phone by its own name with when it was last used, and **Disconnect** ends its key. A code you made but did not scan stays listed as "Code not used yet" until you remove it or make another.

??? note "Settings says a phone cannot reach NotesMCP"
    If NotesMCP listens only on `127.0.0.1`, Settings › Phone says so and offers **Open Network** in place of the code. Choose **My home network** or **The internet** there, restart NotesMCP, and try again.

??? note "Another phone, or the same one again"
    Every code makes a key for one more phone; the phones already connected keep working. If you connect a phone a second time, for example to let it run agents, disconnect its older entry.

!!! tip
    **Copy link** under the code copies the same connection as a `notesmcp://connect` link. Opening that link on the phone fills in the address and key on the app's Connect screen; tap **Connect** to finish. On a phone that is already connected it adds the server as another account. Treat it like a password: anyone with the link can use the key.

## More than one account

The app can be connected to up to five NotesMCP servers at once, for example one at home and one at work. Each is an account with its own lists, unsent changes and attachments; nothing moves between them.

- **Add one:** open **Menu**, tap the account's name at the top, and choose **Add account**. Connecting to a server the phone already has renews that account's key instead of adding it twice; the old key keeps working until you disconnect it in **Settings › Phone**. With five accounts, a connect link does nothing until you sign out of one.
- **Switch:** tap the account's name in **Menu** and choose another. Each account stays as you left it, with anything you were typing. A dot marks an account where something waits for you: changes to review, or an agent asking.
- **Notifications** come from every account and name it. To silence one, open it and turn off **Settings › This account › Notifications from this account**. Its **Name** is there too.
- **Quick add** shows the account it saves to; tap it to choose another.
- **Sign out** ends the open account only and removes its data from the phone. The others stay signed in.

Changes made offline are sent to their own server even while another account is open. If any account may run agents, the whole app locks.

## Connect with your password

If you cannot show a QR code to the phone, sign in with your web password and a code from an authenticator app.

1. On the web, set a sign-in password (see [First run](first-run.md#choose-a-sign-in-password)).
2. Turn on sign-in codes: **Settings › Sign-in › Sign-in codes › Set up**. Scan the code with an authenticator app, type the six-digit code it shows, and select **Turn on sign-in codes**. Save the recovery codes Settings shows next; they are not shown again.
3. In the app, open **Connect** and choose **With a password**.
4. Enter the **Server address** (for example `https://notes.example.com`), your **Sign-in password**, and the **Code from your authenticator app**. A recovery code also works.
5. Optional: tick **Let this phone run agents**.
6. Tap **Connect**.

Signing in with a password works only when both a password and sign-in codes are set up, so a password alone never gives a phone a key. A wrong password and a wrong code get the same answer, and repeated failures from another computer are slowed down.

A phone that signed in this way gets its own key, listed in **Settings › Phone** like the others. Changing the password, or **Sign out every browser** in **Settings › Sign-in**, ends those keys too. Phones paired with the QR code keep working.

## Connect with a key

You can also paste a key. In **Connect**, choose **With a key**, enter the server address, and paste a person key with write access made in **Settings › API keys**. An agent key is refused, because the phone acts as you.

## Plain http and HTTPS

The app accepts a plain `http://` address only for private addresses, such as `192.168.x.x`, `localhost`, or a Tailscale address or name (`100.x.x.x`, `*.ts.net`). That covers **My home network**. For any other address, use `https://`. The app refuses plain http there and offers **I understand the risk, use plain http for this server**; tick it only on a network you trust, because the key would cross it readable.

## The app lock

When the phone may run agents (an admin key), the app always locks: it asks for the phone's screen lock when it opens, or, on a phone without a screen lock, for an app PIN of 4 to 8 digits that you choose. After five wrong PINs, each further wrong try makes you wait before the next one, starting at 30 seconds and doubling up to an hour.

For a phone without that permission, the lock is optional: turn it on in the app's Settings.

## Build and install the app

If the [Releases page](https://github.com/Lokesh-Tallapaneni/NotesMcp/releases) lists a release, download `NotesMCP-android.apk` from it on the phone and open it; Android asks you to allow installs from your browser. A copy you built yourself is signed with another key, so uninstall it first, after its changes have synced.

To build it yourself instead:

The app is a standard Android Gradle project in the repository's `android/` folder (one module, `:app`; package `app.notesmcp.android`). To build a debug copy you need JDK 17 and the Android SDK (compile SDK 35).

1. Point the build at your JDK and SDK, for example:

    ```bash
    export JAVA_HOME=/path/to/jdk-17
    export ANDROID_HOME=/path/to/android-sdk
    ```

2. Build the debug APK from the `android/` folder:

    === "Linux and macOS"

        ```bash
        cd android
        ./gradlew assembleDebug
        ```

    === "Windows"

        ```powershell
        cd android
        .\gradlew.bat assembleDebug
        ```

3. Install it on a phone connected with USB debugging turned on:

    ```bash
    adb install -r app/build/outputs/apk/debug/app-debug.apk
    ```

!!! note "Testing against a server on your laptop"
    With the phone on USB, `adb reverse tcp:8765 tcp:8765` makes the phone's `http://localhost:8765` reach `notesmcp --web` on the laptop, even when NotesMCP listens only on this computer. The mapping ends when the cable is unplugged or adb restarts.

## What next

You are set up. Learn the day-to-day features in [Using NotesMCP](../guide/index.md), bring in more tools from [Sources](../sources/index.md), or run agents you can chat with from the phone in [Agents](../agents/index.md).
