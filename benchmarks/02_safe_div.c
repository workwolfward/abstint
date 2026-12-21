// x > 0 在真分支给出 x ∈ [1, +inf)，除数不含 0。
int main(int x) {
  if (x > 0) {
    return 10 / x;   //@ expect: safe
  }
  return 0;
}
