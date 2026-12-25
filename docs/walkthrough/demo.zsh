# Points this zsh at the demo, from any folder: source docs/walkthrough/demo.zsh
# It sets the PATH, WTT_ROOT, the function wtt and the folder, for this shell only. What is not built yet is built.
() {
	local repo=$1
	builtin cd / # the folder it stands in may be a demo that is gone
	[[ -x $repo/target/release/wtt ]] || make -C $repo build || return
	[[ -e $repo/tmp/demo/ready ]] || sh $repo/docs/walkthrough/demo.sh || return
	typeset -gU path
	path=($repo/target/release $path)
	export WTT_ROOT=$repo/tmp/demo/Programming
	eval "$(command wtt shell)"
	builtin cd $WTT_ROOT/shop
} ${${(%):-%x}:A:h:h:h}
