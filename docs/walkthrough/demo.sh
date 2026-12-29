#!/bin/sh
# Makes a small world of throwaway repositories in ./tmp/demo to try phorest on: sh docs/walkthrough/demo.sh
# Run it again to start over. Nothing outside of ./tmp/demo is read or written.
set -eu

root=$(CDPATH= cd -- "$(dirname "$0")/../.." && pwd -P)
# What follows empties the folder, so it must be this one and not what a link points at.
for d in "$root/tmp" "$root/tmp/demo"; do
	[ ! -L "$d" ] || { echo "$d is a link, and the demo would empty what it points at: nothing done" >&2; exit 1; }
done
demo=$root/tmp/demo
mkdir -p "$demo"
# Whoever runs this may stand in the old demo, and git does not work in a folder that is gone.
cd /
# A trashed worktree can hold folders that are not writable.
chmod -R u+w "$demo"
rm -rf "$demo"
mkdir -p "$demo/remotes" "$demo/Programming/work"
code=$demo/Programming

# None of the settings of whoever runs this, such as signing or hooks.
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1

ago() { # DAYS: the commits from here on are that old
	GIT_COMMITTER_DATE="$(($(date +%s) - $1 * 86400)) +0000"
	export GIT_COMMITTER_DATE GIT_AUTHOR_DATE="$GIT_COMMITTER_DATE"
}

commit() { # FOLDER FILE TEXT MESSAGE
	printf '%s\n' "$3" >>"$1/$2"
	git -C "$1" add -- "$2"
	git -C "$1" commit -qm "$4"
}

repo() { # PATH NAME: a repository with a remote next door
	git init -q --bare -b main "$demo/remotes/$2.git"
	git init -q -b main "$1"
	for s in user.name=Demo user.email=demo@example.invalid commit.gpgSign=false "core.hooksPath=$1/.git/hooks"; do
		git -C "$1" config "${s%%=*}" "${s#*=}"
	done
	printf '.env\ntarget/\n.github/worktrees/\n' >"$1/.gitignore"
	git -C "$1" add .gitignore
	commit "$1" README.md "# $2" "start $2"
	commit "$1" prices.txt "tea 3" "add the prices"
	git -C "$1" remote add origin "$demo/remotes/$2.git"
	git -C "$1" push -q -u origin main
}

tree() { # REPO NAME BRANCH
	git -C "$1" worktree add -q -b "$3" "$1/.github/worktrees/$2" main
}

theirs() { # NAME FILE TEXT MESSAGE: somebody else pushes to main
	git clone -q "$demo/remotes/$1.git" "$demo/somebody"
	git -C "$demo/somebody" config user.name Somebody
	git -C "$demo/somebody" config user.email somebody@example.invalid
	commit "$demo/somebody" "$2" "$3" "$4"
	git -C "$demo/somebody" push -q
	rm -rf "$demo/somebody"
}

shop=$code/shop site=$code/site factory=$code/work/factory
ago 40
repo "$shop" shop
repo "$site" site
repo "$factory" factory

ago 12
tree "$shop" login feat/login
commit "$shop/.github/worktrees/login" login.txt "name and password" "ask for a name"
commit "$shop/.github/worktrees/login" login.txt "stay signed in" "remember who it was"
git -C "$shop" merge -q --squash feat/login >"$demo/said"
git -C "$shop" commit -qm "Login (#12)"
tree "$shop" cart cart
commit "$shop/.github/worktrees/cart" cart.txt "a cart" "add the cart"
git -C "$shop" merge -q --no-ff --no-edit cart
git -C "$shop" push -q

ago 3
tree "$shop" payment feat/payment
pay=$shop/.github/worktrees/payment
commit "$pay" payment.txt "cards" "pay with a card"
commit "$pay" payment.txt "vouchers" "pay with a voucher"
echo "coffee 4" >>"$pay/prices.txt"
echo "ask about refunds" >"$pay/notes.md"
echo "KEY=only-a-demo" >"$pay/.env"
tree "$shop" receipts receipts
commit "$shop/.github/worktrees/receipts" receipts.txt "a receipt" "print a receipt"
tree "$factory" belt fix/belt-speed
commit "$factory/.github/worktrees/belt" belt.txt "slower" "slow the belt down"
tree "$factory" robot-arm feat/robot-arm
arm=$factory/.github/worktrees/robot-arm
commit "$arm" arm.txt "grip" "teach the arm to grip"
mkdir "$arm/target"
dd if=/dev/zero of="$arm/target/build" bs=1000000 count=40 2>"$demo/said"

ago 0
tree "$site" dark-mode dark-mode
commit "$site/.github/worktrees/dark-mode" dark.css "black" "add a dark mode"
tree "$site" header header
commit "$site/.github/worktrees/header" header.html "hello" "add a header"
git -C "$site" merge -q --no-ff --no-edit header
git -C "$site" push -q
theirs site footer.html "bye" "add a footer"
theirs factory prices.txt "bolts 1" "sell bolts"
echo "nuts 2" >>"$factory/prices.txt" # an edit in the way of that one

rm -f "$demo/said"
touch "$demo/ready"
echo "ready: $code"
