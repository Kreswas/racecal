# RaceCal iOS app

SwiftUI app (iOS 17+) that reads the data published by the backend at
`https://kreswas.github.io/racecal/data/`.

## Build on a Mac

```bash
brew install xcodegen
cd ios
xcodegen            # creates RaceCal.xcodeproj from project.yml
open RaceCal.xcodeproj
```

In Xcode: select the RaceCal target, Signing & Capabilities, pick your team, then run on
your iPhone or a simulator. The generated `.xcodeproj` is not committed; run `xcodegen`
again after pulling changes that add files.
