// 被调函数里的断言：x == y 蕴含 x - y == 0；区间域报 WARNING，SMT 排除。
int check_eq(int x, int y) {
  if (x == y) {
    assert(x - y == 0);    //@ expect: safe
  }
  return 0;
}

int main(int x, int y) {
  return check_eq(x, y);
}
