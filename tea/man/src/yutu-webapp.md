# yutu-webapp - keep a website as its own app
## SYNOPSIS
    yutu-webapp add NAME URL | list | open NAME | remove NAME [--forget]
## DESCRIPTION
Each website you add gets an entry in the app list and the dock, its own window with no tabs or address bar, and its own storage, so signing in to one does not sign in the browser or the others. A link to another site opens in the normal web browser. If the web view is not installed, the site opens in the normal browser and the tool says so. Nothing exists until you add one.
## COMMANDS
`add NAME URL`
: add a website to the app list.
`list`
: show the ones added.
`open NAME`
: open its window (the app list runs this).
`remove NAME`
: take it off the app list; its sign-ins are kept.
## OPTIONS
`--forget`
: with remove, also delete its sign-ins and saved data.
`--help`
: show the help.
