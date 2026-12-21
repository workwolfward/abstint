// 关系事实 x == y 使 k = x - y 恒为 0；区间域丢失关系，报越界告警，SMT 排除。
int main(int x, int y) {
  int a[10];
  int k;
  if (x == y && x >= 0) {
    k = x - y;
    a[k] = 1;        //@ expect: safe
  }
  return 0;
}
