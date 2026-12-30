# Joint Command Online player guide

[Quick setup and download](../README.md) ? [Building from source](BUILD.md)

Use **Joint Command Online.exe** on every PC. All players need the same build. This is experimental. Test with disposable campaigns first. It updates your selected saves in place and creates verified backups before replacing them. No game executable or Steam settings are modified.

## Automatic setup

The four optional command files are in the **Tools** folder next to the EXE.

Run **Joint Command Online.exe** on each PC. Normal launch installs the local JointCommand companion mod and the bundled host runtime automatically. If GOH is already running, close it once and keep Joint Command open to finish setup. A standalone sandbox launch skips setup. The app preserves existing mod copies and leaves GOH's enabled mods alone.

The native runtime supports the tested Windows x64 Direct3D 11 build of GOH 1.069.0. It is an unsigned, reduced [ReShade 6.9.1](https://github.com/crosire/reshade/tree/v6.9.1) build with Joint Command built in. It installs one file, `binaries/x64/dxgi.dll`. Keep it out of Workshop. No change to the campaign's mission script or CP settings is required.

Setup verifies the game and library hashes and leaves other graphics add-ons alone. To uninstall, close GOH and run **Remove host runtime.cmd** from this package. This disables automatic runtime installation until you run **Install host runtime.cmd** to restore it. If another graphics add-on occupies the same slot, use manual loading and transfer. Keep the same gameplay mods enabled on every PC.

## UI sandbox

Open **Tools/Lobby demo.cmd** to see your local Steam name and avatar in the ally seat alongside a simulated host. The sandbox keeps both profiles on this PC.

Press **F8** in Joint Command or run **UI Sandbox.cmd** from **Tools**. A separate process opens an admin panel and two working app windows without using the relay. Closing any of the three removes temporary campaigns. Only **Open GOH** exports a permanent, uniquely named **JC Test** copy into your real profile and opens the game.

1. Choose **Create sample lobby** or make a campaign manually in the host window.
2. Choose **Connect ally**. Use either army editor normally or choose **Ready ally** and **Ready host** to fill empty German and British armies with sample squads.
3. After the merge, use **Simulate load** and **Finish with capture** to test a reward split and a captured vehicle. Open **Build Army** in both windows, select the vehicle in the host's reserve and choose **Share unit**. **Finish battle** simulates rewards alone.
4. **Open GOH** in the host window starts the real game using a uniquely named test copy. With the host runtime installed, choose a map and press **Confirm** to open the co-op lobby. The sandbox can observe deployed units and read a completed test result. A simulated ally cannot join Steam or receive real units. Only the temporary sandbox campaigns get the split.
5. Try **Disconnect ally**, **Show sync error** or **Pause / resume updates**. Close any editor before switching scenarios. **Reset sandbox** returns both windows to the start. Temporary campaigns remain available under Continue until exit.

## Campaigns for 2, 3 or 4 players

Choose the total player count in **Host → New campaign**. It includes the host. **Continue** restores the original size and personal allocations. Existing two-player campaigns stay at two players.

Click **Copy code** once and send the same code privately to everyone joining the lobby. In three- and four-player campaigns, Joint Command assigns each new guest the next free seat. Returning players get their original seat and army in any join order. Use the same local profile each time. The code works until the host closes the lobby. When the host reopens the campaign, share the new code with everyone. Keep the files in Joint Command/Identities and Joint Command/Parties with your save backups. The two-window UI sandbox still demonstrates two players.

The host waits for all guests to confirm their current armies before merging. Reopening a builder withdraws readiness. A disconnect during confirmation cancels the merge. Reconnect and select **Ready** again. After a battle the host tracks each delivery separately, so a guest whose result is already saved can acknowledge it again without applying another reward.

To try the editor without a host, choose **Join**, enter **1**, and press **Connect**. This opens a Day 1 German test army using the installed base game and Very High resources. Autosave keeps this test roster in memory until you quit. Enter **1** again to resume it. No connection or campaign files are created.

1. Open GOH once on each PC to set up player profiles. GOH can then stay closed. Use matching game versions and matching mods.
2. Select Host > New campaign. Choose the name, profile, faction, region, enemy, difficulty, economy, operation size and fog of war. Enable the same mods in GOH on every PC before creating a campaign. Region flags and matchups follow the selected profile's active rules. Continue lists Joint Command saves, newest first. Select a row to preview Game Info, then use Load or double-click. Delete requires confirmation and moves only the Joint Command copy to the profile's Archived folder.
3. In the lobby, click **Copy code** and send the same code to all guests. Each guest selects **Join**, pastes the code, connects and chooses a faction. Everyone opens **Build Army**, assigns a squad to stage I and selects **Ready**.
4. Once the armies merge, the host selects **Open GOH**. Choose a map and press **Confirm**. Check that every invited Steam friend has joined the private co-op lobby before starting. Invite missing friends manually if necessary. Without the runtime, load the named campaign and open the co-op lobby manually.
5. Keep all apps connected. The host deploys each stage. Confirm squad control on each PC and use manual transfer if needed. Finish the results screens in GOH and wait for every player to receive their battle report before spending or resupplying.

The empty save stays under Joint Command/Campaigns. The combined campaign appears in GOH after everyone is ready.

## Army editor

With all players connected, scroll the ally roster below the player cards to see deployed squads by stage. Hover over a portrait for its name. The helmet shows CP used and the player's stage limit. All players need the updated app for live previews.

Drag a reinforcement into the deployment panel to buy it directly into the selected stage. Drop it in Veterans to recruit it into reserve. Releasing it inside Reinforcements cancels the drag without spending resources. You can also select a reinforcement and press **Recruit**. Select the veteran, choose stage I and press **Deploy**. Double-clicking or dragging between panels also works. Open **Research tree**, select prerequisites in order, check the RP total and press **Research selected**. Stage II requires a click even when free. Changes autosave locally, including incomplete drafts. **Exit** returns to the connection window. **Ready** validates stage I, sends your current army and shows your name on the host once accepted. Reopening the builder withdraws readiness.
The host supplies the campaign, map progress, unit catalog, crew costs, research dependencies and prices. Client saves are separate for each profile, host seed and faction pairing.

### Equal shares

Host mode reserves each guest’s share before connection. For a campaign detected before its first save, each player gets an equal share of starting resources and any initial spending comes from the host's portion. For an existing campaign, the app divides the remaining MP, AP, RP and SP once. Previous allocations stay in effect. Host drafts autosave separately under Joint Command/Host drafts and only apply to the matching source save. The live slot changes at preparation.

Build Army opens centered on the Joint Command monitor, fitting a 16:9 canvas inside 75% of its width and height. Drag any edge or corner to resize it at the same aspect ratio.

Use **Build Army** for all host edits. It enforces the personal budget and CP caps before applying actions. GOH's own editor still shows the full budget and can spend it. Saving there changes the source and requires planning again. Joint Command cannot undo spending already saved in GOH.

Each commander keeps their own research, purchases, survivors, equipment and reserves. The battle uses the sum of the remaining balances. Each positive net reward is divided equally. For repeating thirds, Joint Command carries the tiny rounding remainder into later rewards so everyone can spend one point after three one-point rewards. For example, in a two-player campaign, if the host has 300 MP left and the ally has 180 MP, earning 101 MP returns 350.5 MP and 230.5 MP respectively. Fractional shares are kept. Campaigns with a previous completed joint return keep their personal balances. The offline demo still uses the full solo budget.

If a newer save conflicts with an edit, **Exit** offers to discard only unsaved changes. A squad with no survivors must be reinforced or moved to reserve. If you need to free CP and cannot afford replacements, **Release** removes a damaged regular unit and its equipment for no refund after confirmation. Linked units remain in your army. Unknown captures can stay in reserve or be released without a refund. They cannot deploy while their cost is unknown. Known units still count against the limits.

### Inspecting the army

Left-drag to orbit around the focus point. Right-drag moves that point. Scroll over the model to zoom. Click a soldier or a roster row to focus and inspect them. Click the selected roster row or the squad title to return to the lineup. Hover over attached gear for an outline and click to inspect it. Supported weapons show collapsible damage, range accuracy and burst accuracy tables. Scroll inside Specifications to see more. Ctrl+F filters the catalog. Deployed portraits are grey in Veterans and stay in color in their assigned stage. The window uses the standard Windows minimize, maximize and restore controls.

The 3D viewer uses local meshes, textures, headgear and infantry idle clips. It requires OpenGL 3.3. Weapon placement and equipment are approximations based on supported definitions. A saved inventory takes precedence when recognized. Unresolved models use static previews or portraits. Some mod assets, vehicle parts and animation variants may be missing.

### Mods and builder limits

The app reads the save's listed mods in order from the game's local mods folder and its Steam Workshop library. It reads loose files and ZIP-format PAKs, including research includes and supported squad macros. All players must install matching versions. The client compares its computed catalog to the host's before editing. Unit portraits and localized names load from the client's installation. The app uses the supplied capture set for panel textures, control artwork and selected fallback views. Joint Command installs its own mission mod only. Install your other mods separately.

Use **Undo** for unsaved edits. **Reinforce** replaces identifiable missing soldiers at their catalog prices. **Resupply** tops up recognized partial infantry ammo stacks using the configured weight rate. Support can be recruited and assigned to the star stage in test mode. Live joint battles do not yet transfer support call-ins. Full equipment restoration, vehicle repairs, custom scripts and some mod-specific unit types are unavailable. The game supplies default equipment for newly created breeds if it honors those defaults when loading. Test with a disposable host campaign before relying on a new army or mod combination.

The HOST tag identifies the host. Player rows show current MP, AP, RP and SP. In a three- or four-player lobby, click **Select** on the intended recipient before opening Build Army. This selects their roster preview and the destination for sharing. Check the seat and name before confirming.

**Share unit** for vehicles and **Share squad** for infantry move a group to the other player's reserve. In a three- or four-player lobby, select the recipient first. Both participants open Build Army. Select a veteran or deployed group and confirm. The recipient accepts or declines. Linked vehicles, crew and inventory move together. The sender gets no refund. Known costs count against the recipient's total CP and their own stage limits. Equipment with an unknown CP cost can be shared and kept in reserve. Deployment requires a known cost. Completed transfers clear Undo on both sides. If disconnected, reconnect to the same campaign, open both editors and choose Retry share. Unconfirmed transfers block further edits and Ready until resolved.

## Shared deployment

The host calls in each numbered stage for everyone. Empty stages stay empty. With the host runtime installed, each deployed member has a temporary battle registration. Joint Command matches the expected Steam names against the actual team and checks ownership after each transfer. A missing, extra, duplicated or changed player name can prevent automatic transfer. Use distinct names in a private lobby with trusted friends and check control after deployment.

For three or four players, leave the legacy mission mod disabled. Use the included native runtime or transfer each player's squads manually.

The older mission mod is a separate fallback. The app creates JointCommand from the installed GOH files if no local or Workshop copy is present. For that fallback, enable JointCommand last on every PC and restart GOH. Its mission script assumes AI in slot 1, host in 2 and ally in 3. The native path does not enable the mission mod or require those fixed slots.

**Invitations** use case-sensitive Base62 letters and digits. Use the updated EXE on every PC for shared JC4 invitations. Two-player lobbies still use JC3 codes. The client also accepts earlier invitation formats.

**Mission conflicts** can occur when other mods replace map/multi/dcg_script.inc. The default mod extends the stock GOH 1.069 script. Faction and map additions that keep the stock mission include can share it. Custom mission builds are preserved. Maps that bypass the shared include or change player ordering need separate support.

**Experimental**. Verify that the ally can issue move orders and the host retains their own squads. If GOH removes registrations, the active player changes or a transfer fails, use the exchange menu for only the affected squads. Avoid a whole-stage transfer.

GOH may change the seed and rewrite inventory details while creating a lobby. Joint Command verifies the combined squads, member IDs, unit types, campaign settings, map layout and balances before accepting the new seed. **Continue** recognizes that verified lobby and its result after a restart. The original seed still identifies each personal save when all armies return.

Joint Command reads the host's active resource tier and matching mod overrides. It divides every stage limit and the total CP equally between the commanders. Each army must fit its own share. In a two-player campaign, if a stage has 75 CP, each gets 37.5 CP. Whole-point squads can spend up to 37 CP each. Neither player can borrow the other's allowance.

For example, a campaign with 550 total CP and these stage settings gives the following shares.

| CP allowance | I | II | III | IV | V | Total including known reserves |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Each of 2 players | 30 | 40 | 50 | 60 | 70 | 275 |
| Each of 3 players | 20 | 26⅔ | 33⅓ | 40 | 46⅔ | 183⅓ |
| Each of 4 players | 15 | 20 | 25 | 30 | 35 | 137.5 |
| Team | 60 | 80 | 100 | 120 | 140 | 550 |

Joint Command checks these allowances when preparing the armies. It leaves the game's own capacity settings unchanged. All players should use matching game versions and enabled mods.

## Return and continue

Keep GOH open. Finish its result and loot screens. Leave Joint Command running on every PC until each player gets a battle report. Avoid spending resources, moving units or resupplying in the combined save. The host app checks the campaign name, profile, game rules, expected battle number and save contents. After a stable result, the host runtime returns from the clean Conquest screen to the main menu. If the game is waiting on another screen or the runtime is unavailable, return to the main menu manually.

Joint Command requests focus and shows your change in MP, AP, RP and SP plus roster changes. Windows can flash the taskbar if another application is active. Each player keeps their own survivors and undeployed reserves. **Build Army** remains a manual choice. All players select Ready again to prepare the next battle.

**Captured equipment** follows its last verified controller when available. Unclaimed equipment and conflicting vehicle records go straight to host reserve with their linked crew. The host can use **Share unit** to pass them to a specific ally. Carried items stay with the surviving soldiers. The game must save the equipment for it to be recovered. An ambiguous original infantry squad may still need an ownership decision.

Negative resource changes block recovery. The host map advances for everyone. If the connection drops during return, reconnect the same profiles. Joint Command can resume an interrupted slot change and confirm an already-saved result without applying it twice. Keep the Joint Command folder, including the share records and receipts, between sessions.

Backups are in Documents\My Games\gates of hell\Joint Command under each Joint session's backups directory and Client backups. Backup filenames are content hashes. Keep the session folders until all players have checked their armies. If the game changes a slot before replacement, the app stops. Do not overwrite a newer campaign with an older snapshot.

## Connection and privacy

The apps exchange the active Steam account ID, display name, cached avatar and army faction. If the avatar is unavailable, the menu shows an initial. These details come from the other app and do not verify Steam account ownership. Only pair with someone you trust. The invitation is private. The host shares the selected conquest, including its map and roster, when the guest connects. The host receives a campaign-specific random profile identifier for seat recovery in larger sessions. Lobby members see each other’s faction, name, balances and deployed roster. Ready sends a personal army to the host. The apps exchange research, inventory, squad records, settings, balances, names and the resulting strategic map data. The public Magic Wormhole transit relay at transit.magic-wormhole.io on TCP port 4001 sees IP addresses, timing and traffic volume. The peers use TLS with a pinned certificate fingerprint and a private invitation token. The relay may be unavailable. Choosing a campaign starts the internet relay automatically.

## Verification

The packaged smoke checks cover startup, the host, the builder and a simulated round. Local tests cover a loopback connection, interrupted file replacements, dropped confirmations, equal shares, crew grouping, capture assignment and transfer planning. The supported GOH build has loaded a named test save, opened the co-op lobby after Confirm and returned a completed campaign to the main menu. Automatic squad control and capture attribution still need verification in live battles on separate PCs.

Tests cover save registration after ID collisions, script generation, mod mismatches, split cleanup, resource balances, local sessions for two to four players, and recovery when a guest misses a result. Live squad control and compatibility with custom mission scripts need a multi-PC test.

## Steam invites

Use the **?** in the lower left of Host or Join for the in-app steps. All players should sign in to Steam as friends before opening Joint Command. After **Confirm**, the host runtime checks each connected ally’s Steam ID against the local friends list and the name sent with their army. It uses the new Steam lobby or a new join string published by GOH. The sandbox never sends invitations. If automatic inviting is unavailable, use Steam's Invite to Game. The host still launches the battle.

Only join trusted players. The profile is reported by the connected app. Matching a Steam friend's name and ID does not prove the peer owns the account.
