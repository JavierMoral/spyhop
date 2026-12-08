# The bundle of the worktree

- The bundle of this worktree is in `../bundles`. Run `bundle start` from the
  worktree. The first time, it creates the bundle from the commit at `HEAD`. It
  starts the portal and prints its URL. `bundle status` prints the URL again,
  and `bundle stop` stops the portal.
- To deploy a module, run `"$(git rev-parse --show-toplevel)/gradlew" deploy`
  from the module directory. The portal uses the deployed module at once.
- The log of the portal is `../bundles/logs/catalina.out`.
- The administrator is `test@liferay.com` with the password `test`. Sign in at
  `/c/portal/login`.
- The headless APIs take Basic authentication with the administrator. Their
  list is at `/o/headless-delivery/v1.0/openapi.json`.
- Site Builder > Pages of the guest site is at
  `/group/guest/~/control_panel/manage/pages`. A page is at
  `/web/guest<friendly URL>`.
