# App-specific R8 rules. Compose and AndroidX ship their own consumer rules.

# Tink (pulled in by androidx.security-crypto) references build-time annotations that are not shipped.
-dontwarn com.google.errorprone.annotations.**
