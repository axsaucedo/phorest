# Points this zsh at the demo: source docs/walkthrough/demo.zsh
# It sets the PATH, PHOREST_ROOT and the functions phorest and demo, for this shell only. What is not built yet is built.
typeset -g phorest_clone=${${(%):-%x}:A:h:h:h}
typeset -gU path
path=($phorest_clone/target/release $path)
export PHOREST_ROOT=$phorest_clone/tmp/demo/Programming

demo() { # goes to the demo from any folder. demo new makes it anew first
	builtin cd / # the folder it stands in may be a demo that is gone
	[[ -x $phorest_clone/target/release/phorest ]] || make -C $phorest_clone build || return
	[[ $1 != new && -e $phorest_clone/tmp/demo/ready ]] || sh $phorest_clone/docs/walkthrough/demo.sh || return
	builtin cd $PHOREST_ROOT/shop
}

demo && eval "$(command phorest shell)"
