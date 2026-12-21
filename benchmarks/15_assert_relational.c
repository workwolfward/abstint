// 守卫 x == y 蕴含 x - y == 0，但区间域无法证明该断言。
int main(int x, int y) {
  if (x == y) {
    assert(x - y == 0);    //@ expect: safe
  }
  return 0;
}
