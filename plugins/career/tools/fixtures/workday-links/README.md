# Inert Workday link source data

These `.py.txt` files are reduced, inert parser fixtures extracted from the existing frozen e413 code snapshot. They are never original module execution inputs. The tests copy them to an isolated parser directory and the source builder only emits the purity-gated pval/pget/pnode closure. Driver functions and JS literals remain evidence, not executable browser programs in this fixture.

`source-pins.json` distinguishes raw source hashes from reduced fixture hashes and retains targeted source lines/AST/literal hashes. `apply_workday.fill_links` fixes order, paths, dedicated/URL AIDs and Add guard; the profile getter is not a replacement interpretation of `@links`.

The native page in the test is supplied protocol data with explicit complete inventories and distinct row identity. It is not a fresh employer DOM capture or proof that a current Workday page supplies these reader contracts. No browser, account or native action is needed to run this slice. See `docs/workday-links-data.md` for the exact supported and unsupported boundaries.
