// assert 作为 assume：断言对任意输入可能失败（两条都报 CONFIRMED），
// 但断言之后 x 被区间收紧到 [0, 7]，a[x] 由此被证明安全。
int main(int x) {
  int a[8];
  assert(x >= 0);   //@ expect: bug
  assert(x < 8);    //@ expect: bug
  a[x] = 0;         //@ expect: safe
  return 0;
}
