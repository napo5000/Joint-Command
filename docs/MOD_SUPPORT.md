# Playing with mods

On every PC, install the same mod versions, enable them in the same order in GoH, apply the changes and close the game. Open Joint Command and start a new campaign. When you continue, use the same mods and order. If you see a mismatch, check Steam downloads and GoH’s active mods, then restart Joint Command on each PC.

The host chooses the campaign region and AI opponent. Allies can pick any playable nation in the active roster, including the AI’s nation. Your units and progress belong to your player slot. To give a squad to a teammate, use **Build Army → Share unit** and choose their name.

## What has been tested

These are local tests with installed Workshop files, disposable campaigns and simulated battle results. Steam invitations, live squad ownership and the game's post-battle saves still need testing on separate PCs.

| Mod | Local checks | Limits |
| --- | --- | --- |
| [West 81](https://steamcommunity.com/sharedfiles/filedetails/?id=2897299509) with [Code:X](https://steamcommunity.com/sharedfiles/filedetails/?id=3261086933) | Six factions, 14 Europe maps and four operation sizes | Apply West 81 and restart GoH before enabling Code:X. |
| West 81, Code:X and [Code:X AI Overhaul](https://steamcommunity.com/sharedfiles/filedetails/?id=3636883799) | Five regions and 1,114 regular unit cards across six factions | Data checks only. On GoH 1.069.0 the installed AI Overhaul 1.6.1 stack crashed twice before the main menu while loading vision_generic.inc. Use West 81 and Code:X alone until the game starts with the add-on. |
| [MACE](https://steamcommunity.com/sharedfiles/filedetails/?id=2905667604) | Four armies, Japanese officer CP bonuses and construction research | The Workshop lists Scorched Earth as required. |
| MACE followed by [MACE Infantry Rebalanced](https://steamcommunity.com/sharedfiles/filedetails/?id=3728547582) | Two armies, two stages, CP changes across six research trees, stealth and multiplayer XP thresholds | GoH handles casualty rolls. Evacuation tags and veteran records survived a simulated battle return. |
| [Valour](https://steamcommunity.com/sharedfiles/filedetails/?id=2537987794) | Three armies, coalition research, multi-vehicle squads and custom regions | Run it alone. The author warns against combining it with other mods. |
| [Domino Effect Alpha](https://steamcommunity.com/sharedfiles/filedetails/?id=3665969499) | Two armies, conversion factions, equipment and custom stage limits | Data testing only. The installed mod lists GoH 1.064.0 as its maximum version. Joint Command targets 1.069.0. |
| Hearts of Conquest | Joint Command detects the separate campaign manager and stops before creating a campaign. | Two managers cannot safely control the same campaign. |

Separate checks against the installed add-ons found 150 Ostfront missions with More Conquest Maps and 31 with the base game. Reduced Infantry CP changed 59 German unit costs. The x4 resource mod raised the standard starting budget from 900 to 3,600 MP.

Joint Command reads the active profile and the campaign’s saved mod order. It resolves packed and loose rules, included files, maps, research, prices, labels and preview assets. Players compare the resulting catalog and a fingerprint of gameplay files when joining. No Workshop content is bundled with the app.

If a patch loses every unit list to a later mod or references an undefined unit template, check the warning in New campaign or Build Army. Apply any required base mod first, then its patch. Joint Command leaves GoH’s load order alone.

Joint Command reads GoH’s XML layouts in the active mod order for Create Conquest, Load Conquest, Build Army and Research. Supported controls follow the layout’s positions, spacing, visibility, enabled state, labels and styling. Moving a panel also moves its click and drag targets. This includes army lists, stage slots, resource counters and the unit preview. Joint Command adds co-op controls such as Players, Share and Ready. Custom scripted widgets still need explicit support.

Select your battle target on GoH’s strategic map. Code:X AI Overhaul supplies its own AI scripts, which run in GoH. Its USA research tree references six units declared only for other factions. Those references do not unlock a USA purchase.

Joint Command resolves the mounted roster, its templates and any price overrides. It adds the base price to the scaled member costs and rounds up to the configured multiple, if any. A spawnable crew member with no matching unit entry adds no separate MP or CP. The three affected MACE vehicles are now purchasable. The M18 Hellcat costs 660 MP, and Black Cat and Thunder VII cost 760 MP each on the tested version.

## Mods without Conquest

If Joint Command shows **This mod doesn’t support Conquest**, disable the multiplayer-only mod or enable a compatible Conquest add-on in GoH. For example, Born in the Fire: Aeternum alone has no native Conquest roster. Joint Command skips it before creating a campaign. If you have a generated **JointCommandConquest** mod from an older build, disable it in GoH.

Joint Command supports one to five standard deployment stages and reads their CP limits from the campaign economy. Custom mission modes need installed Conquest data. Scripted off-map support cannot be assigned as a normal squad. Joint Command reads declarative purchase lists and leaves custom Lua behavior to GoH.

## Reproduce the installed-mod tests

After [setting up Python](BUILD.md), install the Workshop examples in the table in the same Steam library as GoH. Set the path below to your game folder. The tests write disposable profiles and saves.

```powershell
$env:JC_PARSER_GAME_ROOT = 'D:\SteamLibrary\steamapps\common\Call to Arms - Gates of Hell'
Push-Location src
try {
    ..\.venv\Scripts\python.exe -B -m unittest tests.test_mod_stack tests.test_mod_catalog_parser tests.test_campaign_mods_creation tests.test_mod_previews tests.test_workshop_campaign
} finally {
    Pop-Location
    Remove-Item Env:JC_PARSER_GAME_ROOT
}
```
